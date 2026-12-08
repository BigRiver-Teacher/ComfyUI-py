"""本地回环 Web 服务与 JSON API（仅监听 127.0.0.1）。"""
from __future__ import annotations

import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional

from .jobs import JobManager, ScanBlocked
from .paths import normalize_path
from .workflow import scan_workflow

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
MAX_BODY = 20 * 1024 * 1024


class BadRequest(Exception):
    pass


def _read_json(handler: BaseHTTPRequestHandler) -> Dict[str, Any]:
    length = int(handler.headers.get("Content-Length", "0") or 0)
    if length <= 0:
        raise BadRequest("请求体为空")
    if length > MAX_BODY:
        raise BadRequest("请求体超过 20MB 限制")
    raw = handler.rfile.read(length)
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise BadRequest("请求体不是合法 JSON")
    if not isinstance(data, dict):
        raise BadRequest("请求体必须是 JSON 对象")
    return data


class WebHandler(BaseHTTPRequestHandler):
    server_version = "ComfyBatchWeb/0.2"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        line = fmt % args
        if "/api/job/" in line or "/api/health" in line:
            return
        sys.stderr.write("[web] %s\n" % line)

    # ---------- responses ----------
    def _headers(self, status: int, content_type: str, length: int, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()

    def _send_json(self, payload: Any, status: int = 200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._headers(status, "application/json; charset=utf-8", len(body))
        self.wfile.write(body)

    def _send_bytes(self, body: bytes, content_type: str, status: int = 200):
        self._headers(status, content_type, len(body))
        self.wfile.write(body)

    def _error(self, message: str, status: int = 400, extra: Optional[Dict[str, Any]] = None):
        payload = {"error": message}
        if extra:
            payload.update(extra)
        self._send_json(payload, status)

    # ---------- static ----------
    def _serve_static(self, name: str):
        if not name or name == "/":
            name = "index.html"
        name = os.path.basename(name)
        path = os.path.join(STATIC_DIR, name)
        if not os.path.isfile(path):
            self._error("文件不存在", 404)
            return
        ctype = mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as f:
            body = f.read()
        self._send_bytes(body, ctype + ("; charset=utf-8" if ctype.startswith("text/") or ctype.endswith("javascript") else ""))

    # ---------- GET ----------
    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        manager: JobManager = self.server.manager
        if path in ("/", "/index.html"):
            self._serve_static("index.html")
        elif path.startswith("/static/"):
            self._serve_static(path[len("/static/"):])
        elif path == "/api/defaults":
            recovery = manager.recovery
            self._send_json({
                "server": manager.server,
                "out_dir": manager.default_out_dir,
                "upload_dir": manager.upload_dir,
                "recovery": {
                    "requeued": len(recovery.get("requeued", [])),
                    "missed": len(recovery.get("missed", [])),
                    "running_failed": len(recovery.get("running_failed", [])),
                    "grace_seconds": recovery.get("grace_seconds", 0),
                },
            })
        elif path == "/api/health":
            try:
                manager.client.get("/system_stats", timeout=5)
                online = True
            except Exception:
                online = False
            self._send_json({"online": online, "server": manager.server})
        elif path == "/api/jobs":
            self._send_json({"jobs": manager.list_jobs()})
        elif path.startswith("/api/job/"):
            job_id = path[len("/api/job/"):]
            job = manager.get_job(job_id)
            if not job:
                self._error("任务不存在", 404)
            else:
                self._send_json(job)
        elif path == "/api/preview":
            self._preview(parsed.query)
        else:
            self._error("接口不存在", 404)

    def _preview(self, query: str):
        params = urllib.parse.parse_qs(query)
        job_id = (params.get("job_id") or [""])[0]
        file_path = (params.get("path") or [""])[0]
        manager: JobManager = self.server.manager
        job = manager.get_job(job_id)
        if not job:
            self._error("任务不存在", 404)
            return
        allowed = {os.path.realpath(p) for p in job.get("files", [])}
        real = os.path.realpath(file_path)
        if real not in allowed:
            self._error("无权访问该文件", 403)
            return
        if not os.path.isfile(real):
            self._error("文件不存在", 404)
            return
        ctype = mimetypes.guess_type(real)[0] or "application/octet-stream"
        with open(real, "rb") as f:
            body = f.read()
        self._send_bytes(body, ctype)

    # ---------- POST ----------
    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        try:
            body = _read_json(self)
        except BadRequest as exc:
            self._error(str(exc), 400)
            return

        manager: JobManager = self.server.manager
        if path == "/api/upload":
            self._upload(body, manager)
        elif path == "/api/scan":
            self._scan(body, manager)
        elif path == "/api/run":
            self._run(body, manager)
        elif path == "/api/pick-folder":
            self._pick_folder(body)
        else:
            self._error("接口不存在", 404)

    def _pick_folder(self, body: Dict[str, Any]):
        initial = body.get("initial_dir", "")
        initial = normalize_path(initial) if initial else ""
        command = [sys.executable, "-m", "comfy_batch.folder_picker"]
        if initial:
            command.append(initial)
        env = dict(os.environ)
        env["PYTHONUTF8"] = "1"
        try:
            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=600,
                env=env,
                cwd=os.path.dirname(os.path.dirname(__file__)),
            )
        except subprocess.TimeoutExpired:
            self._error("等待选择文件夹超时，请重试", 408)
            return
        except Exception as exc:
            self._error("无法打开系统文件夹选择器：%s" % exc, 500)
            return

        lines = [line for line in (result.stdout or "").splitlines() if line.strip()]
        if result.returncode != 0 or not lines:
            detail = (result.stderr or result.stdout or "").strip()
            if not detail:
                detail = "进程退出码 %s，未返回结果" % result.returncode
            self._error("文件夹选择器不可用：%s" % detail[:1000], 400)
            return
        try:
            payload = json.loads(lines[-1])
        except Exception:
            self._error("文件夹选择器返回了无效结果", 500)
            return
        if payload.get("error"):
            self._error(str(payload["error"]), 400)
            return
        selected = normalize_path(payload.get("path", "")) if payload.get("path") else ""
        self._send_json({"path": selected, "cancelled": not bool(selected)})

    def _upload(self, body: Dict[str, Any], manager: JobManager):
        filename = os.path.basename(str(body.get("filename", "")))
        content = body.get("content")
        if not filename.lower().endswith(".json"):
            self._error("只允许上传 .json 工作流", 400)
            return
        if not isinstance(content, str) or not content.strip():
            self._error("文件内容为空", 400)
            return
        try:
            json.loads(content)
        except Exception as exc:
            self._error("JSON 解析失败：%s" % exc, 400)
            return
        safe_name = "".join(ch for ch in filename if ch.isalnum() or ch in "._-（）()") or "workflow.json"
        target = os.path.join(manager.upload_dir, safe_name)
        stem, ext = os.path.splitext(target)
        index = 1
        while os.path.exists(target):
            target = "%s_%d%s" % (stem, index, ext)
            index += 1
        with open(target, "w", encoding="utf-8") as f:
            f.write(content)
        self._send_json({"path": target})

    def _scan(self, body: Dict[str, Any], manager: JobManager):
        workflow = normalize_path(body.get("path", ""))
        if not workflow:
            self._error("缺少工作流路径", 400)
            return
        if not os.path.isfile(workflow):
            self._error("工作流文件不存在：%s" % workflow, 400)
            return
        online = True
        try:
            object_info = manager.client.object_info()
        except Exception:
            online = False
            object_info = None
        report = scan_workflow(workflow, object_info=object_info)
        if not online:
            report.warnings.append("ComfyUI 未连接，仅完成离线静态扫描；修复服务后才能执行")
        self._send_json({"online": online, "report": report.to_dict()})

    def _run(self, body: Dict[str, Any], manager: JobManager):
        due_at = None
        run_at = str(body.get("run_at", "") or "").strip()
        delay_seconds = body.get("delay_seconds")
        try:
            if run_at:
                due_at = datetime.fromisoformat(run_at.replace("Z", "+00:00")).timestamp()
                if due_at <= time.time() + 1:
                    self._error("指定执行时间必须晚于当前时间", 400)
                    return
            elif delay_seconds not in (None, ""):
                seconds = float(delay_seconds)
                if seconds <= 0:
                    self._error("延迟时间必须大于 0", 400)
                    return
                due_at = time.time() + seconds
        except ValueError:
            self._error("执行时间格式无效", 400)
            return
        try:
            job = manager.create_job(
                workflow=str(body.get("path", "")),
                seed_start=body.get("seed_start"),
                seed_end=body.get("seed_end"),
                step=body.get("step", 1),
                out_dir=str(body.get("out_dir", "")),
                targets=body.get("targets") or [],
                allow_inactive=bool(body.get("allow_inactive", False)),
                due_at=due_at,
            )
        except ScanBlocked as exc:
            self._send_json({
                "error": "工作流预检未通过",
                "report": exc.report.to_dict(),
            }, 400)
        except ValueError as exc:
            self._error(str(exc), 400)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            self._error("无法连接本地 ComfyUI：%s" % exc, 503)
        except Exception as exc:
            self._error("创建任务失败：%s" % exc, 500)
        else:
            self._send_json({"job_id": job.id, "job": job.to_dict()})


class WebServer:
    def __init__(self, host: str, port: int, comfy_server: str,
                 default_out_dir: str, upload_dir: str, db_path: str,
                 grace_seconds: int = 300):
        self.manager = JobManager(
            comfy_server, default_out_dir, upload_dir, db_path,
            grace_seconds=grace_seconds,
        )
        self.httpd = ThreadingHTTPServer((host, port), WebHandler)
        self.httpd.manager = self.manager
        self.host, self.port = self.httpd.server_address[:2]
        self.thread: Optional[threading.Thread] = None

    @property
    def url(self) -> str:
        return "http://%s:%d/" % (self.host, self.port)

    def start(self):
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self

    def serve_forever(self):
        print("ComfyUI 批量抽卡工具已启动：%s" % self.url, flush=True)
        print("按 Ctrl+C 停止。", flush=True)
        self.httpd.serve_forever()

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.manager.shutdown()
        if self.thread:
            self.thread.join(timeout=3)
