"""ComfyUI HTTP 客户端与严格串行批跑执行器。"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence

from .output import download_image, unique_path
from .planner import SeedTarget, apply_seeds, verify_only_targets_changed


class FatalBatchError(RuntimeError):
    """提交阶段的系统性错误：继续尝试其余种子没有意义。"""


class ComfyClient:
    def __init__(self, server: str = "http://127.0.0.1:8188", timeout: int = 30):
        self.server = server.rstrip("/")
        self.timeout = timeout

    def get(self, path: str, timeout: Optional[int] = None) -> Dict[str, Any]:
        with urllib.request.urlopen(
            self.server + path, timeout=timeout or self.timeout
        ) as response:
            return json.loads(response.read().decode("utf-8"))

    def post(self, path: str, payload: Any, timeout: Optional[int] = None) -> Dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.server + path,
            data=data,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=timeout or self.timeout) as response:
            return json.loads(response.read().decode("utf-8"))

    def object_info(self) -> Dict[str, Any]:
        return self.get("/object_info", timeout=30)

    def reachable(self) -> bool:
        try:
            self.get("/system_stats", timeout=5)
            return True
        except Exception:
            return False


def http_error_detail(exc: urllib.error.HTTPError) -> str:
    try:
        body = exc.read().decode("utf-8", "replace")
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            if "node_errors" in parsed:
                return "HTTP %d: %s" % (exc.code, json.dumps(parsed["node_errors"], ensure_ascii=False)[:1500])
            if "error" in parsed:
                return "HTTP %d: %s" % (exc.code, json.dumps(parsed["error"], ensure_ascii=False)[:1500])
        return "HTTP %d: %s" % (exc.code, body[:1000])
    except Exception:
        return "HTTP %d" % exc.code


def history_error(entry: Dict[str, Any]) -> str:
    status = entry.get("status", {}) or {}
    messages = status.get("messages", []) or []
    tail = messages[-3:] if messages else []
    return "执行错误: " + json.dumps(tail, ensure_ascii=False)[:1500]


class BatchRunner:
    """严格串行：上一个任务完成并取图后才提交下一个。"""

    def __init__(self, client: ComfyClient, prompt: Dict[str, Any],
                 targets: Sequence[SeedTarget], out_dir: str,
                 poll_interval: float = 2.0, timeout: int = 1200):
        self.client = client
        self.prompt = prompt
        self.targets = list(targets)
        self.out_dir = out_dir
        self.poll_interval = poll_interval
        self.timeout = timeout

    def _collect_images(self, entry: Dict[str, Any], prompt_run: Dict[str, Any]) -> List[Dict[str, Any]]:
        images = []
        for nid, node_output in (entry.get("outputs", {}) or {}).items():
            class_type = prompt_run.get(str(nid), {}).get("class_type", "")
            for img in (node_output or {}).get("images", []) or []:
                if img.get("type", "output") == "output" or "SaveImage" in class_type:
                    item = dict(img)
                    item["_node_id"] = str(nid)
                    images.append(item)
        return images

    def run(self, seeds: Sequence[int],
            callback: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
        summary: Dict[str, Any] = {
            "success": [],
            "failed": [],
            "aborted": False,
            "abort_reason": None,
        }
        reserved = set()

        for seed in seeds:
            record: Dict[str, Any] = {"seed": seed}
            try:
                prompt_run = apply_seeds(self.prompt, self.targets, int(seed))
            except Exception as exc:
                record["reason"] = "种子注入失败: %s" % exc
                summary["failed"].append(record)
                if callback:
                    callback(record)
                continue

            if not verify_only_targets_changed(self.prompt, prompt_run, self.targets):
                record["reason"] = "内部校验失败：除目标 seed 外还有参数被改动"
                summary["failed"].append(record)
                if callback:
                    callback(record)
                continue

            try:
                response = self.client.post("/prompt", {
                    "prompt": prompt_run,
                    "client_id": "comfy-batch-%s" % seed,
                })
            except urllib.error.HTTPError as exc:
                reason = "提交被拒绝 " + http_error_detail(exc)
                record["reason"] = reason
                summary["failed"].append(record)
                summary["aborted"] = True
                summary["abort_reason"] = reason
                if callback:
                    callback(record)
                break
            except Exception as exc:
                reason = "提交异常: %s" % exc
                record["reason"] = reason
                summary["failed"].append(record)
                summary["aborted"] = True
                summary["abort_reason"] = reason
                if callback:
                    callback(record)
                break

            prompt_id = response.get("prompt_id")
            if not prompt_id:
                reason = "提交未返回 prompt_id: %s" % json.dumps(response, ensure_ascii=False)[:500]
                record["reason"] = reason
                summary["failed"].append(record)
                summary["aborted"] = True
                summary["abort_reason"] = reason
                if callback:
                    callback(record)
                break

            record["prompt_id"] = prompt_id
            deadline = time.time() + self.timeout
            entry = None
            while time.time() < deadline:
                try:
                    history = self.client.get("/history/" + urllib.parse.quote(str(prompt_id)))
                except Exception as exc:
                    reason = "轮询 history 失败: %s" % exc
                    record["reason"] = reason
                    summary["failed"].append(record)
                    break
                if prompt_id in history:
                    entry = history[prompt_id]
                    break
                time.sleep(self.poll_interval)

            if "reason" in record:
                if callback:
                    callback(record)
                continue

            if entry is None:
                try:
                    self.client.post("/interrupt", {})
                except Exception:
                    pass
                reason = "等待 %ds 后任务仍未完成" % self.timeout
                record["reason"] = reason
                summary["failed"].append(record)
                if callback:
                    callback(record)
                continue

            status = entry.get("status", {}) or {}
            if status.get("status_str") == "error":
                record["reason"] = history_error(entry)
                summary["failed"].append(record)
                if callback:
                    callback(record)
                continue

            images = self._collect_images(entry, prompt_run)
            if not images:
                record["reason"] = "执行完成但 SaveImage 没有输出图片"
                summary["failed"].append(record)
                if callback:
                    callback(record)
                continue

            try:
                saved = []
                for index, img in enumerate(images):
                    dest = unique_path(
                        self.out_dir, int(seed), str(img.get("filename", "output.png")), reserved
                    )
                    download_image(self.client.server, img, dest)
                    reserved.add(os.path.abspath(dest))
                    saved.append(dest)
            except Exception as exc:
                record["reason"] = "图片取回失败: %s" % exc
                summary["failed"].append(record)
                if callback:
                    callback(record)
                continue

            record["status"] = "success"
            record["files"] = saved
            record["comfyui_files"] = [img.get("filename") for img in images]
            summary["success"].append(record)
            if callback:
                callback(record)

        summary["total"] = len(seeds)
        summary["success_count"] = len(summary["success"])
        summary["failed_count"] = len(summary["failed"])
        return summary
