import os
import unittest

from comfy_batch.workflow import (
    convert_to_api,
    detect_format,
    find_seed_locations,
    scan_workflow,
    validate_prompt,
)

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "minimal_ui.json")


class WorkflowTests(unittest.TestCase):
    def test_scan_and_bypass_conversion(self):
        report = scan_workflow(FIXTURE, object_info=None)
        self.assertEqual(report.format, "ui")
        self.assertTrue(report.ok, report.blockers)
        self.assertEqual(len(report.seed_locations), 2)
        by_node = {loc.node_id: loc for loc in report.seed_locations}
        self.assertTrue(by_node["1"].active)
        self.assertTrue(by_node["1"].reachable)
        self.assertFalse(by_node["2"].active)
        self.assertTrue(by_node["2"].reachable)
        self.assertNotIn("2", report.api_prompt)
        self.assertEqual(report.api_prompt["4"]["inputs"]["samples"], ["1", 0])
        self.assertEqual(report.api_prompt["1"]["inputs"]["seed"], 111)
        self.assertEqual(report.api_prompt["5"]["inputs"]["filename_prefix"], "ComfyUI")

    def test_detect_api_format(self):
        doc = {"1": {"class_type": "KSampler", "inputs": {"seed": 1}}}
        self.assertEqual(detect_format(doc), "api")

    def test_api_seed_locations(self):
        doc = {
            "1": {"class_type": "KSampler", "inputs": {"seed": 7}},
            "5": {"class_type": "SaveImage", "inputs": {
                "images": ["1", 0], "filename_prefix": "x"
            }},
        }
        locations = find_seed_locations(doc, "api", None)
        self.assertEqual(len(locations), 1)
        self.assertEqual(locations[0].input_name, "seed")
        self.assertTrue(locations[0].active)
        self.assertTrue(locations[0].reachable)

    def test_validate_prompt_reports_blockers(self):
        object_info = {
            "KSampler": {"input": {"required": {
                "seed": ["INT", {}],
                "steps": ["INT", {}],
                "sampler_name": [["euler", "dpmpp_2m"], {}],
            }}},
            "SaveImage": {"input": {"required": {
                "images": ["IMAGE", {}],
                "filename_prefix": ["STRING", {}],
            }}},
        }
        prompt = {
            "1": {"class_type": "KSampler", "inputs": {
                "seed": 1, "sampler_name": "bad", "steps": 8
            }},
            "5": {"class_type": "SaveImage", "inputs": {"images": ["1", 0]}},
            "9": {"class_type": "MissingNode", "inputs": {}},
        }
        blockers, _ = validate_prompt(prompt, object_info)
        joined = "\n".join(blockers)
        self.assertIn("MissingNode", joined)
        self.assertIn("bad", joined)
        self.assertIn("缺少必填输入", joined)

    def test_convert_api_format_is_copy(self):
        doc = {"1": {"class_type": "KSampler", "inputs": {"seed": 1}}}
        converted = convert_to_api(doc, "api")
        converted["1"]["inputs"]["seed"] = 2
        self.assertEqual(doc["1"]["inputs"]["seed"], 1)


if __name__ == "__main__":
    unittest.main()
