#!/usr/bin/env python3
"""一键启动前的环境检查：Python、ComfyUI、端口、目录写权限。"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from comfy_batch.paths import normalize_path  # noqa: E402


def check_python() -> bool:
    return sys.version_info >= (3, 10)


def check_comfy(url: str) -> tuple[bool, str]:
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/system_stats", timeout=4) as response:
            if response.status == 200:
                return True, "ComfyUI 可访问"
            return False, "ComfyUI 返回 HTTP %d" % response.status
    except Exception as exc:
        return False, str(exc)


def port_in_use(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def ensure_dirs(out_dir: str, db_path: str, upload_dir: str) -> list[str]:
    errors = []
    targets = [
        (out_dir, "输出目录"),
        (os.path.dirname(db_path), "数据库目录"),
        (upload_dir, "上传目录"),
    ]
    for path, label in targets:
        try:
            os.makedirs(path, exist_ok=True)
            probe = os.path.join(path, ".comfy_batch_write_test")
            with open(probe, "w", encoding="utf-8") as handle:
                handle.write("ok")
            os.remove(probe)
        except Exception as exc:
            errors.append("%s不可写：%s (%s)" % (label, path, exc))
    return errors


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="ComfyUI 批量抽卡启动前检查")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--comfy-url", default="http://127.0.0.1:8188")
    parser.add_argument("--out", default=str(ROOT / "output"))
    parser.add_argument("--db", default=str(ROOT / "data" / "jobs.sqlite3"))
    parser.add_argument("--upload-dir", default=str(ROOT / "uploads"))
    args = parser.parse_args(argv)

    out_dir = normalize_path(args.out)
    db_path = normalize_path(args.db)
    upload_dir = normalize_path(args.upload_dir)

    print("ComfyUI 批量抽卡 · 启动前检查")
    print("项目目录：%s" % ROOT)
    print("Python：%s" % sys.version.split()[0])
    print("ComfyUI：%s" % args.comfy_url)
    print("Web：http://%s:%d/" % (args.host, args.port))

    if not check_python():
        print("[FAIL] 需要 Python 3.10 或更高版本。")
        return 1
    print("[OK] Python 版本满足要求")

    comfy_ok, comfy_message = check_comfy(args.comfy_url)
    if not comfy_ok:
        print("[FAIL] 无法连接 ComfyUI：%s" % comfy_message)
        print("       请先启动 ComfyUI，确认 %s/system_stats 可访问。" % args.comfy_url.rstrip("/"))
        return 1
    print("[OK] %s" % comfy_message)

    dir_errors = ensure_dirs(out_dir, db_path, upload_dir)
    if dir_errors:
        for error in dir_errors:
            print("[FAIL] " + error)
        return 1
    print("[OK] 输出、数据库、上传目录可写")

    if port_in_use(args.host, args.port):
        print("[BUSY] 端口 %d 已被占用，可能已有服务在运行。" % args.port)
        print("       将直接打开 http://%s:%d/，不会重复启动。" % (args.host, args.port))
        return 2

    print("[OK] 端口 %d 可用" % args.port)
    print("检查通过，可以启动。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
