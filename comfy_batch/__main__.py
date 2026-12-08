"""命令行入口：scan（只读扫描）与 run（严格串行抽卡）。"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Dict

from .executor import BatchRunner, ComfyClient
from .planner import default_target, generate_seeds, infer_targets
from .web import WebServer
from .workflow import ScanReport, load_workflow, scan_workflow


def _dump(data: Dict[str, Any], path: str = None):
    text = json.dumps(data, ensure_ascii=False, indent=2)
    print(text)
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")


def _cmd_scan(args):
    client = ComfyClient(args.server)
    object_info = None
    if not args.offline:
        try:
            object_info = client.object_info()
        except Exception as exc:
            print("无法连接本地 ComfyUI，已退回离线静态扫描：%s" % exc, file=sys.stderr)
    report = scan_workflow(args.workflow, object_info=object_info)
    _dump(report.to_dict(), args.json)
    return 0 if report.ok else 2


def _cmd_run(args):
    client = ComfyClient(args.server)
    try:
        object_info = client.object_info()
    except Exception as exc:
        print("错误：无法连接本地 ComfyUI (%s)：%s" % (args.server, exc), file=sys.stderr)
        return 2

    report: ScanReport = scan_workflow(args.workflow, object_info=object_info, out_dir=args.out)
    if not report.ok:
        _dump(report.to_dict())
        print("预检未通过，已拒绝执行。", file=sys.stderr)
        return 2
    for warning in report.warnings:
        print("警告：" + warning, file=sys.stderr)

    try:
        targets = (
            infer_targets(report.seed_locations, args.seed_node)
            if args.seed_node else default_target(report.seed_locations)
        )
    except Exception as exc:
        print("目标 seed 解析失败：%s" % exc, file=sys.stderr)
        return 2

    location_map = {(str(loc.node_id), loc.input_name): loc for loc in report.seed_locations}
    for target in targets:
        loc = location_map.get(target)
        if loc and (not loc.active or not loc.reachable):
            if not args.allow_inactive:
                print(
                    "错误：所选 seed 节点 %s:%s 处于 bypass/mute 或未连接输出；"
                    "如确需修改请加 --allow-inactive" % target,
                    file=sys.stderr,
                )
                return 2

    try:
        seeds = generate_seeds(args.seed_start, args.seed_end, args.step, args.max_seeds)
    except Exception as exc:
        print("种子范围无效：%s" % exc, file=sys.stderr)
        return 2

    print("目标 seed 位置: %s" % targets, file=sys.stderr)
    print("种子数量: %d" % len(seeds), file=sys.stderr)

    def progress(record):
        if record.get("status") == "success":
            print("完成 seed=%d -> %s" % (record["seed"], ", ".join(record["files"])), file=sys.stderr)
        else:
            print("失败 seed=%s: %s" % (record.get("seed"), record.get("reason", "")), file=sys.stderr)

    runner = BatchRunner(
        client=client,
        prompt=report.api_prompt,
        targets=targets,
        out_dir=args.out,
        poll_interval=args.poll,
        timeout=args.timeout,
    )
    started = time.time()
    summary = runner.run(seeds, callback=progress)

    _, after_sha = load_workflow(args.workflow)
    summary["workflow_sha256_before"] = report.sha256
    summary["workflow_sha256_after"] = after_sha
    summary["workflow_unchanged"] = after_sha == report.sha256
    summary["elapsed_seconds"] = round(time.time() - started, 2)
    summary["targets"] = [list(t) for t in targets]

    _dump(summary, args.report)
    if not summary["workflow_unchanged"]:
        print("严重错误：工作流文件在本次运行中被修改！", file=sys.stderr)
        return 1
    if summary["aborted"] or summary["failed_count"]:
        return 1
    return 0


def _cmd_web(args):
    server = WebServer(
        host=args.host,
        port=args.port,
        comfy_server=args.server,
        default_out_dir=args.out,
        upload_dir=args.upload_dir,
        db_path=args.db,
        grace_seconds=args.grace_minutes * 60,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在停止...", file=sys.stderr)
    finally:
        server.stop()
    return 0


def build_parser():
    parser = argparse.ArgumentParser(prog="comfy_batch", description="ComfyUI 本地批量抽卡核心引擎")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="只读扫描工作流并列出 seed 位置与数量")
    p_scan.add_argument("--workflow", required=True)
    p_scan.add_argument("--server", default="http://127.0.0.1:8188")
    p_scan.add_argument("--offline", action="store_true", help="仅离线静态扫描")
    p_scan.add_argument("--json", dest="json", help="扫描报告写入 JSON 文件")
    p_scan.set_defaults(func=_cmd_scan)

    p_run = sub.add_parser("run", help="按种子范围严格串行生成")
    p_run.add_argument("--workflow", required=True)
    p_run.add_argument("--seed-start", type=int, required=True)
    p_run.add_argument("--seed-end", type=int, required=True)
    p_run.add_argument("--step", type=int, default=1)
    p_run.add_argument("--max-seeds", type=int, default=10000)
    p_run.add_argument("--out", required=True)
    p_run.add_argument("--server", default="http://127.0.0.1:8188")
    p_run.add_argument("--seed-node", action="append", default=[],
                       help="可重复；格式 ID 或 ID:INPUT，默认第一个可用 KSampler seed")
    p_run.add_argument("--allow-inactive", action="store_true")
    p_run.add_argument("--poll", type=float, default=2.0)
    p_run.add_argument("--timeout", type=int, default=1200)
    p_run.add_argument("--report", help="运行汇总写入 JSON 文件")
    p_run.set_defaults(func=_cmd_run)

    p_web = sub.add_parser("web", help="启动本地网页界面")
    p_web.add_argument("--host", default="127.0.0.1")
    p_web.add_argument("--port", type=int, default=8765)
    p_web.add_argument("--server", default="http://127.0.0.1:8188")
    p_web.add_argument("--out", default=os.path.join(os.getcwd(), "output"))
    p_web.add_argument("--upload-dir", default=os.path.join(os.getcwd(), "uploads"))
    p_web.add_argument("--db", default=os.path.join(os.getcwd(), "data", "jobs.sqlite3"))
    p_web.add_argument("--grace-minutes", type=int, default=5,
                       help="启动时错过任务仍自动补跑的宽限分钟数")
    p_web.set_defaults(func=_cmd_web)
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
