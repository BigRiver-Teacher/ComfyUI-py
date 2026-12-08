import base64
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from comfy_batch.executor import BatchRunner, ComfyClient

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8AAAwAB/AF+gAAAAABJRU5ErkJggg=="
)


class MockHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, body: bytes, content_type: str, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, obj, status=200):
        self._send(json.dumps(obj).encode("utf-8"), "application/json", status)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        if self.path == "/prompt":
            payload = json.loads(body.decode("utf-8"))
            seed = payload["prompt"]["1"]["inputs"]["seed"]
            pid = "p%d" % (len(self.server.jobs) + 1)
            self.server.jobs[pid] = {"seed": seed, "prompt": payload["prompt"]}
            self.server.events.append(("submit", seed))
            self._send_json({"prompt_id": pid})
        elif self.path == "/interrupt":
            self._send_json({})
        else:
            self._send_json({"error": "not found"}, 404)

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path.startswith("/history/"):
            pid = parsed.path.rsplit("/", 1)[-1]
            job = self.server.jobs.get(pid)
            if not job:
                self._send_json({"error": "missing"}, 404)
                return
            self.server.events.append(("history", job["seed"]))
            if job["seed"] == getattr(self.server, "error_seed", None):
                self._send_json({
                    pid: {
                        "status": {
                            "status_str": "error",
                            "messages": [{
                                "type": "execution_error",
                                "data": {"exception_message": "boom"},
                            }],
                        },
                        "outputs": {},
                    }
                })
                return
            images = [{
                "filename": "ComfyUI_%s.png" % job["seed"],
                "subfolder": "",
                "type": "output",
            }]
            self._send_json({
                pid: {
                    "status": {"status_str": "success", "messages": []},
                    "outputs": {"5": {"images": images}},
                }
            })
        elif parsed.path == "/view":
            query = parse_qs(parsed.query)
            filename = query.get("filename", [""])[0]
            seed = int(filename.replace("ComfyUI_", "").replace(".png", ""))
            self.server.events.append(("view", seed))
            self._send(PNG, "image/png")
        else:
            self._send_json({"error": "not found"}, 404)


class ExecutorMockTests(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), MockHandler)
        self.server.jobs = {}
        self.server.events = []
        self.server.error_seed = None
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = ComfyClient("http://127.0.0.1:%d" % self.server.server_port)
        self.prompt = {
            "1": {"class_type": "KSampler", "inputs": {"seed": 0, "steps": 8}},
            "5": {"class_type": "SaveImage", "inputs": {
                "images": ["1", 0], "filename_prefix": "ComfyUI"
            }},
        }

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_strict_serial_and_duplicate_naming(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = BatchRunner(
                self.client, self.prompt, [("1", "seed")], tmp,
                poll_interval=0.01, timeout=10,
            )
            summary = runner.run([10, 11])
            self.assertEqual(summary["success_count"], 2)
            self.assertEqual(summary["failed_count"], 0)
            names = [os.path.basename(p) for rec in summary["success"] for p in rec["files"]]
            self.assertEqual(names, ["10.png", "11.png"])
            for record in summary["success"]:
                self.assertIn("elapsed_seconds", record)
                self.assertIn("generate_seconds", record)
                self.assertIn("download_seconds", record)
                self.assertGreaterEqual(record["elapsed_seconds"], 0)
            self.assertEqual(
                self.server.events,
                [("submit", 10), ("history", 10), ("view", 10),
                 ("submit", 11), ("history", 11), ("view", 11)],
            )

            self.server.events.clear()
            summary2 = runner.run([10, 11])
            names2 = [os.path.basename(p) for rec in summary2["success"] for p in rec["files"]]
            self.assertEqual(names2, ["10（1）.png", "11（1）.png"])
            self.assertEqual(
                self.server.events,
                [("submit", 10), ("history", 10), ("view", 10),
                 ("submit", 11), ("history", 11), ("view", 11)],
            )


    def test_execution_error_is_isolated_and_batch_continues(self):
        self.server.error_seed = 21
        with tempfile.TemporaryDirectory() as tmp:
            runner = BatchRunner(
                self.client, self.prompt, [("1", "seed")], tmp,
                poll_interval=0.01, timeout=10,
            )
            summary = runner.run([20, 21, 22])
            self.assertEqual(summary["success_count"], 2)
            self.assertEqual(summary["failed_count"], 1)
            self.assertEqual(summary["failed"][0]["seed"], 21)
            self.assertIn("boom", summary["failed"][0]["reason"])
            self.assertEqual(
                [os.path.basename(p) for rec in summary["success"] for p in rec["files"]],
                ["20.png", "22.png"],
            )
            self.assertEqual(
                self.server.events,
                [("submit", 20), ("history", 20), ("view", 20),
                 ("submit", 21), ("history", 21),
                 ("submit", 22), ("history", 22), ("view", 22)],
            )


if __name__ == "__main__":
    unittest.main()
