import unittest

from comfy_batch.planner import (
    apply_seeds,
    default_target,
    generate_seeds,
    infer_targets,
    seed_values,
    verify_only_targets_changed,
)


class PlannerTests(unittest.TestCase):
    def setUp(self):
        self.prompt = {
            "1": {"class_type": "KSampler", "inputs": {
                "seed": 111, "steps": 8, "sampler_name": "euler"
            }},
            "2": {"class_type": "KSampler", "inputs": {
                "seed": 999, "steps": 8, "sampler_name": "euler"
            }},
            "5": {"class_type": "SaveImage", "inputs": {"filename_prefix": "ComfyUI"}},
        }

    def test_generate_seeds_inclusive_and_large_ints(self):
        start = 367322932406570
        seeds = generate_seeds(start, start + 2)
        self.assertEqual(seeds, [start, start + 1, start + 2])
        self.assertEqual(generate_seeds(1, 5, 2), [1, 3, 5])

    def test_generate_seeds_rejects_bad_range(self):
        with self.assertRaises(ValueError):
            generate_seeds(5, 1)
        with self.assertRaises(ValueError):
            generate_seeds(1, 10, 0)

    def test_only_target_seed_changes(self):
        changed = apply_seeds(self.prompt, [("1", "seed")], 777)
        self.assertEqual(changed["1"]["inputs"]["seed"], 777)
        self.assertEqual(changed["2"]["inputs"]["seed"], 999)
        self.assertEqual(changed["1"]["inputs"]["steps"], 8)
        self.assertTrue(verify_only_targets_changed(self.prompt, changed, [("1", "seed")]))
        self.assertFalse(verify_only_targets_changed(self.prompt, changed, [("2", "seed")]))
        self.assertEqual(seed_values(self.prompt, ["seed"]), {("1", "seed"): 111, ("2", "seed"): 999})

    def test_refuses_to_replace_linked_input(self):
        prompt = {"1": {"class_type": "KSampler", "inputs": {"seed": ["9", 0]}}}
        with self.assertRaises(ValueError):
            apply_seeds(prompt, [("1", "seed")], 5)

    def test_infer_and_default_targets(self):
        class Loc:
            def __init__(self, nid, node_type, name="seed", active=True, reachable=True):
                self.node_id = nid
                self.node_type = node_type
                self.input_name = name
                self.active = active
                self.reachable = reachable

        locations = [
            Loc("2", "KSampler", active=False),
            Loc("1", "KSampler"),
        ]
        self.assertEqual(infer_targets(locations, ["1"]), [("1", "seed")])
        self.assertEqual(infer_targets(locations, ["2:seed", "1"]), [("2", "seed"), ("1", "seed")])
        self.assertEqual(default_target(locations), [("1", "seed")])


if __name__ == "__main__":
    unittest.main()
