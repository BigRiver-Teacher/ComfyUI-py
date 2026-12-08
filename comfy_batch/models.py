"""任务数据模型。"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional


def format_ts(value: Optional[float]) -> Optional[str]:
    if value is None:
        return None
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(value))


@dataclass
class Job:
    id: str
    workflow: str
    out_dir: str
    seeds: List[int]
    targets: List[List[str]]
    status: str = "queued"
    created_at: float = field(default_factory=time.time)
    due_at: float = field(default_factory=time.time)
    started_at: Optional[float] = None
    finished_at: Optional[float] = None
    total: int = 0
    done: int = 0
    current_seed: Optional[int] = None
    last_status: str = ""
    success: List[Dict[str, Any]] = field(default_factory=list)
    failed: List[Dict[str, Any]] = field(default_factory=list)
    files: List[str] = field(default_factory=list)
    abort_reason: Optional[str] = None
    error: Optional[str] = None
    note: Optional[str] = None
    recovered: bool = False
    preflight_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["seeds_text"] = [str(seed) for seed in self.seeds]
        data["current_seed_text"] = None if self.current_seed is None else str(self.current_seed)
        now = time.time()
        end = self.finished_at or (now if self.status == "running" else None)
        data["elapsed_seconds"] = (
            round(max(0.0, end - self.started_at), 3)
            if self.started_at is not None and end is not None else 0.0
        )
        data["queue_wait_seconds"] = (
            round(max(0.0, self.started_at - self.due_at), 3)
            if self.started_at is not None else 0.0
        )
        durations = [
            float(record["elapsed_seconds"])
            for record in (self.success + self.failed)
            if isinstance(record.get("elapsed_seconds"), (int, float))
        ]
        data["average_seed_seconds"] = (
            round(sum(durations) / len(durations), 3) if durations else 0.0
        )
        for record in data["success"] + data["failed"]:
            if record.get("seed") is not None:
                record["seed_text"] = str(record["seed"])
        data["progress"] = (self.done / self.total * 100.0) if self.total else 0.0
        data["created_at_text"] = format_ts(self.created_at)
        data["due_at_text"] = format_ts(self.due_at)
        data["started_at_text"] = format_ts(self.started_at)
        data["finished_at_text"] = format_ts(self.finished_at)
        data["seed_range_text"] = (
            "%s" % data["seeds_text"][0] if len(data["seeds_text"]) == 1
            else "%s – %s" % (data["seeds_text"][0], data["seeds_text"][-1])
        ) if data["seeds_text"] else "—"
        data["workflow_name"] = self.workflow.replace("\\", "/").rsplit("/", 1)[-1]
        return data
