"""本地任务管理：SQLite 持久化 + 单工作线程调度。"""
from __future__ import annotations

import os
import sys
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

from .executor import BatchRunner, ComfyClient
from .models import Job
from .paths import normalize_path
from .planner import generate_seeds
from .store import JobStore
from .workflow import ScanReport, scan_workflow


class ScanBlocked(ValueError):
    def __init__(self, report: ScanReport):
        super().__init__("工作流预检未通过")
        self.report = report


class JobManager:
    def __init__(self, server: str, default_out_dir: str, upload_dir: str,
                 db_path: str, grace_seconds: int = 300):
        self.server = server
        self.default_out_dir = normalize_path(default_out_dir)
        self.upload_dir = normalize_path(upload_dir)
        os.makedirs(self.upload_dir, exist_ok=True)
        self.client = ComfyClient(server)
        self.store = JobStore(db_path)
        self.recovery = self.store.recover(grace_seconds=grace_seconds)
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.worker = threading.Thread(target=self._loop, name="comfy-batch-worker", daemon=True)
        self.worker.start()

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                job = self.store.claim_next_due(time.time())
            except Exception as exc:
                sys.stderr.write("[scheduler] 领取任务失败：%s\n" % exc)
                self.stop_event.wait(1.0)
                continue
            if job is not None:
                try:
                    self._run_job(job)
                except Exception as exc:
                    sys.stderr.write("[scheduler] 执行任务 %s 时发生未捕获异常：%s\n" % (job.id, exc))
                continue
            self.wake.wait(timeout=1.0)
            self.wake.clear()

    def _run_job(self, job: Job):
        preflight_seconds = 0.0
        try:
            preflight_started = time.time()
            object_info = self.client.object_info()
            report = scan_workflow(job.workflow, object_info=object_info, out_dir=job.out_dir)
            preflight_seconds = round(time.time() - preflight_started, 3)
            job.preflight_seconds = preflight_seconds
            if not report.ok:
                self.store.finish(
                    job.id, "failed", [], [], [],
                    None, "执行前预检失败：" + "；".join(report.blockers),
                    preflight_seconds=preflight_seconds,
                )
                return

            def callback(record):
                job.done += 1
                self.store.update_progress(
                    job.id,
                    done=job.done,
                    current_seed=record.get("seed"),
                    last_status="success" if record.get("status") == "success" else "failed",
                )

            runner = BatchRunner(
                client=self.client,
                prompt=report.api_prompt,
                targets=[tuple(t) for t in job.targets],
                out_dir=job.out_dir,
            )
            summary = runner.run(job.seeds, callback=callback)
            status = "success" if not summary["failed"] and not summary["aborted"] else "failed"
            files = [path for record in summary["success"] for path in record.get("files", [])]
            self.store.finish(
                job.id, status,
                summary["success"], summary["failed"], files,
                summary.get("abort_reason"), None,
                preflight_seconds=preflight_seconds,
            )
        except Exception as exc:
            self.store.finish(
                job.id, "failed", [], [], [],
                None, "任务执行异常：%s" % exc,
                preflight_seconds=preflight_seconds,
            )

    def create_job(self, workflow: str, seed_start, seed_end, step, out_dir: str,
                   targets: List[List[str]], allow_inactive: bool = False,
                   due_at: Optional[float] = None) -> Job:
        workflow = normalize_path(workflow)
        if not os.path.isfile(workflow):
            raise ValueError("工作流文件不存在：%s" % workflow)
        out_dir = normalize_path(out_dir) or self.default_out_dir
        out_dir = normalize_path(out_dir)
        try:
            start = int(str(seed_start).strip())
            end = int(str(seed_end).strip())
            step_value = int(str(step).strip())
        except Exception:
            raise ValueError("种子范围必须是整数")

        now = time.time()
        due_at = now if due_at is None else float(due_at)
        if due_at < now:
            due_at = now
        status = "queued" if due_at <= now + 0.5 else "scheduled"
        seeds = generate_seeds(start, end, step_value)

        object_info = self.client.object_info()
        report = scan_workflow(workflow, object_info=object_info, out_dir=out_dir)
        if not report.ok:
            raise ScanBlocked(report)

        location_map = {(str(loc.node_id), loc.input_name): loc for loc in report.seed_locations}
        normalized_targets: List[List[str]] = []
        for raw in targets or []:
            if not isinstance(raw, (list, tuple)) or len(raw) != 2:
                raise ValueError("目标 seed 格式应为 [节点ID, 输入名]")
            key = (str(raw[0]), str(raw[1]))
            loc = location_map.get(key)
            if loc is None:
                raise ValueError("工作流中未找到 seed 位置：%s:%s" % key)
            if not allow_inactive and (not loc.active or not loc.reachable):
                raise ValueError("所选 seed 位置 %s:%s 处于 bypass/mute 或未连接输出" % key)
            if list(key) not in normalized_targets:
                normalized_targets.append(list(key))
        if not normalized_targets:
            raise ValueError("请至少选择一个 seed 位置")

        job = Job(
            id=uuid.uuid4().hex[:12],
            workflow=workflow,
            out_dir=out_dir,
            seeds=seeds,
            targets=normalized_targets,
            status=status,
            created_at=now,
            due_at=due_at,
            total=len(seeds),
        )
        self.store.insert(job)
        self.wake.set()
        return job

    def get_job(self, job_id: str) -> Optional[Dict[str, Any]]:
        job = self.store.get(job_id)
        return job.to_dict() if job else None

    def list_jobs(self, limit: int = 30) -> List[Dict[str, Any]]:
        return [job.to_dict() for job in self.store.list(limit)]

    def counts(self) -> Dict[str, int]:
        return self.store.counts()

    def shutdown(self):
        self.stop_event.set()
        self.wake.set()
        self.worker.join(timeout=3)
