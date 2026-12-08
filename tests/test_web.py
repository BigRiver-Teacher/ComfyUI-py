import base64
import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
import urllib.error
import urllib.parse
import urllib.request
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

from comfy_batch.web import WebServer

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8AAAwAB/AF+gAAAAABJRU5ErkJggg=="
)
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "minimal_api.json")


class MockComfyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, body: bytes, ctype="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, payload, status=200):
        self._send(json.dumps(payload).encode("utf-8"), status=status)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/object_info":
            self._json({
                "KSampler": {"input": {"required": {
                    "seed": ["INT", {}],
                    "steps": ["INT", {}],
                }}},
                "SaveImage": {"input": {"required": {
                    "images": ["IMAGE", {}],
                    "filename_prefix": ["STRING", {}],
                }}},
            })
        elif path == "/system_stats":
            self._json({"system": {"comfyui_version": "mock"}, "devices": []})
        elif path.startswith("/history/"):
            pid = path.rsplit("/", 1)[-1]
            job = self.server.jobs.get(pid)
            if not job:
                self._json({"error": "missing"}, 404)
                return
            self._json({
                pid: {
                    "status": {"status_str": "success", "messages": []},
                    "outputs": {"5": {"images": [{
                        "filename": "ComfyUI_%s.png" % job["seed"],
                        "subfolder": "",
                        "type": "output",
                    }]}},
                }
            })
        elif path == "/view":
            self._send(PNG, "image/png")
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        if self.path == "/prompt":
            payload = json.loads(body.decode("utf-8"))
            seed = payload["prompt"]["1"]["inputs"]["seed"]
            pid = "mock-%d" % (len(self.server.jobs) + 1)
            self.server.jobs[pid] = {"seed": seed}
            self._json({"prompt_id": pid})
        else:
            self._json({"error": "not found"}, 404)


class WebTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mock = HTTPServer(("127.0.0.1", 0), MockComfyHandler)
        self.mock.jobs = {}
        self.mock_thread = threading.Thread(target=self.mock.serve_forever, daemon=True)
        self.mock_thread.start()
        self.web = WebServer(
            "127.0.0.1", 0,
            "http://127.0.0.1:%d" % self.mock.server_port,
            os.path.join(self.tmp.name, "output"),
            os.path.join(self.tmp.name, "uploads"),
            os.path.join(self.tmp.name, "data", "jobs.sqlite3"),
        )
        self.web.start()
        self.base = self.web.url.rstrip("/")

    def tearDown(self):
        if getattr(self, "web", None):
            self.web.stop()
        self.mock.shutdown()
        self.mock.server_close()
        self.mock_thread.join(timeout=2)
        self.tmp.cleanup()

    def request(self, method, path, payload=None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            headers={"Content-Type": "application/json"},
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as response:
                raw = response.read()
                ctype = response.headers.get("Content-Type", "")
                if "json" in ctype:
                    return response.status, json.loads(raw.decode("utf-8"))
                return response.status, raw
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw.decode("utf-8"))
            except Exception:
                return exc.code, raw.decode("utf-8", "replace")

    def wait_job(self, job_id, timeout=5):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            status, job = self.request("GET", "/api/job/" + job_id)
            last = job
            if status == 200 and job["status"] in ("success", "failed"):
                return job
            time.sleep(0.05)
        self.fail("任务未在 %.1fs 内结束，最后状态=%s due=%s started=%s error=%s" % (
            timeout,
            last.get("status") if last else "?",
            last.get("due_at_text") if last else "?",
            last.get("started_at_text") if last else "?",
            last.get("error") if last else "?",
        ))

    def test_index_and_scan(self):
        status, body = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("ComfyUI", body.decode("utf-8"))

        status, payload = self.request("POST", "/api/scan", {"path": FIXTURE})
        self.assertEqual(status, 200)
        self.assertTrue(payload["online"])
        self.assertTrue(payload["report"]["ok"])
        self.assertEqual(payload["report"]["seed_count"], 1)
        self.assertEqual(payload["report"]["seed_locations"][0]["current_value_text"], "111")

    def test_pick_folder_endpoint(self):
        class FakeResult:
            returncode = 0
            stderr = ""
            stdout = '{"path": "%s"}\n' % os.path.join(self.tmp.name, "selected").replace("\\", "\\\\")

        with patch("comfy_batch.web.subprocess.run", return_value=FakeResult()) as run:
            status, payload = self.request("POST", "/api/pick-folder", {
                "initial_dir": os.path.join(self.tmp.name, "start"),
            })
        self.assertEqual(status, 200, payload)
        self.assertFalse(payload["cancelled"])
        self.assertEqual(payload["path"], os.path.join(self.tmp.name, "selected"))
        self.assertIn("-m", run.call_args.args[0])
        self.assertIn("comfy_batch.folder_picker", run.call_args.args[0])

    def test_upload_then_scan(self):
        with open(FIXTURE, encoding="utf-8") as handle:
            content = handle.read()
        status, payload = self.request("POST", "/api/upload", {
            "filename": "minimal_api.json", "content": content
        })
        self.assertEqual(status, 200)
        self.assertTrue(os.path.isfile(payload["path"]))
        status, scan = self.request("POST", "/api/scan", {"path": payload["path"]})
        self.assertEqual(status, 200)
        self.assertTrue(scan["report"]["ok"])

    def test_run_serial_and_preview_and_duplicate_names(self):
        payload = {
            "path": FIXTURE,
            "seed_start": "10",
            "seed_end": "11",
            "step": "1",
            "out_dir": os.path.join(self.tmp.name, "out"),
            "targets": [["1", "seed"]],
        }
        status, created = self.request("POST", "/api/run", payload)
        self.assertEqual(status, 200, created)
        job = self.wait_job(created["job_id"])
        self.assertEqual(job["status"], "success")
        self.assertEqual(len(job["success"]), 2)
        self.assertGreaterEqual(job["preflight_seconds"], 0)
        self.assertGreaterEqual(job["elapsed_seconds"], 0)
        for record in job["success"]:
            self.assertIn("elapsed_seconds", record)
        names = [os.path.basename(p) for record in job["success"] for p in record["files"]]
        self.assertEqual(names, ["10.png", "11.png"])

        first_file = job["success"][0]["files"][0]
        status, body = self.request(
            "GET",
            "/api/preview?job_id=%s&path=%s" % (job["id"], urllib.parse.quote(first_file)),
        )
        self.assertEqual(status, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))

        status, created2 = self.request("POST", "/api/run", payload)
        self.assertEqual(status, 200, created2)
        job2 = self.wait_job(created2["job_id"])
        self.assertEqual(job2["status"], "success", job2.get("error"))
        names2 = [os.path.basename(p) for record in job2["success"] for p in record["files"]]
        self.assertEqual(names2, ["10（1）.png", "11（1）.png"])

    def test_large_seed_strings_are_exact(self):
        seed = "367322932406570"
        status, created = self.request("POST", "/api/run", {
            "path": FIXTURE,
            "seed_start": seed,
            "seed_end": seed,
            "step": "1",
            "out_dir": os.path.join(self.tmp.name, "large-seed"),
            "targets": [["1", "seed"]],
        })
        self.assertEqual(status, 200, created)
        job = self.wait_job(created["job_id"])
        self.assertEqual(job["status"], "success")
        self.assertEqual(job["success"][0]["seed_text"], seed)
        self.assertEqual(os.path.basename(job["success"][0]["files"][0]), seed + ".png")

    def test_delayed_execution_triggers(self):
        clean_out = os.path.join(self.tmp.name, "delayed")
        dirty_out = " \u200b" + clean_out + "\u200d "
        status, created = self.request("POST", "/api/run", {
            "path": FIXTURE,
            "seed_start": "10",
            "seed_end": "10",
            "step": "1",
            "out_dir": dirty_out,
            "targets": [["1", "seed"]],
            "delay_seconds": "1",
        })
        self.assertEqual(status, 200, created)
        self.assertEqual(created["job"]["status"], "scheduled")
        self.assertTrue(created["job"]["due_at_text"])
        self.assertEqual(created["job"]["out_dir"], os.path.abspath(clean_out))
        job = self.wait_job(created["job_id"], timeout=8)
        self.assertEqual(job["status"], "success")
        self.assertEqual(job["success"][0]["seed_text"], "10")
        self.assertTrue(os.path.isfile(job["success"][0]["files"][0]))
        self.assertTrue(job["success"][0]["files"][0].startswith(os.path.abspath(clean_out)))

    def test_scheduled_job_survives_restart(self):
        db_path = os.path.join(self.tmp.name, "data", "jobs.sqlite3")
        status, created = self.request("POST", "/api/run", {
            "path": FIXTURE,
            "seed_start": "12",
            "seed_end": "12",
            "step": "1",
            "out_dir": os.path.join(self.tmp.name, "restart"),
            "targets": [["1", "seed"]],
            "delay_seconds": "3600",
        })
        self.assertEqual(status, 200, created)
        job_id = created["job_id"]
        due_text = created["job"]["due_at_text"]
        self.assertEqual(created["job"]["status"], "scheduled")

        self.web.stop()
        self.web = None

        self.web = WebServer(
            "127.0.0.1", 0,
            "http://127.0.0.1:%d" % self.mock.server_port,
            os.path.join(self.tmp.name, "output"),
            os.path.join(self.tmp.name, "uploads"),
            db_path,
        )
        self.web.start()
        self.base = self.web.url.rstrip("/")

        status, job = self.request("GET", "/api/job/" + job_id)
        self.assertEqual(job["status"], "scheduled")
        self.assertEqual(job["due_at_text"], due_text)

        # 把到期时间改到现在，验证重启后的调度器能领取并执行持久化任务
        conn = sqlite3.connect(db_path)
        try:
            conn.execute("UPDATE jobs SET due_at=? WHERE id=?", (time.time() - 1, job_id))
            conn.commit()
        finally:
            conn.close()
        job = self.wait_job(job_id, timeout=10)
        self.assertEqual(job["status"], "success")
        self.assertEqual(job["success"][0]["seed_text"], "12")

    def test_absolute_time_scheduling_and_past_rejected(self):
        future = (datetime.now() + timedelta(minutes=5)).isoformat(timespec="seconds")
        status, created = self.request("POST", "/api/run", {
            "path": FIXTURE,
            "seed_start": "10",
            "seed_end": "10",
            "targets": [["1", "seed"]],
            "run_at": future,
        })
        self.assertEqual(status, 200, created)
        self.assertEqual(created["job"]["status"], "scheduled")
        self.assertTrue(created["job"]["due_at_text"])

        past = (datetime.now() - timedelta(minutes=5)).isoformat(timespec="seconds")
        status, payload = self.request("POST", "/api/run", {
            "path": FIXTURE,
            "seed_start": "10",
            "seed_end": "10",
            "targets": [["1", "seed"]],
            "run_at": past,
        })
        self.assertEqual(status, 400)
        self.assertIn("晚于当前时间", payload["error"])

    def test_rejects_unknown_and_inactive_targets(self):
        status, payload = self.request("POST", "/api/run", {
            "path": FIXTURE,
            "seed_start": "10",
            "seed_end": "10",
            "targets": [["99", "seed"]],
        })
        self.assertEqual(status, 400)
        self.assertIn("未找到", payload["error"])

        bypass_path = os.path.join(self.tmp.name, "bypass.json")
        with open(FIXTURE, encoding="utf-8") as handle:
            doc = json.load(handle)
        doc["1"]["mode"] = 4
        with open(bypass_path, "w", encoding="utf-8") as f:
            json.dump(doc, f)
        status, payload = self.request("POST", "/api/run", {
            "path": bypass_path,
            "seed_start": "10",
            "seed_end": "10",
            "targets": [["1", "seed"]],
        })
        self.assertEqual(status, 400)
        self.assertIn("bypass", payload["error"])


if __name__ == "__main__":
    unittest.main()
