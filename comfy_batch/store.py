"""SQLite 任务持久化与原子调度。"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import contextmanager
from typing import Any, Dict, List, Optional

from .models import Job

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    workflow TEXT NOT NULL,
    out_dir TEXT NOT NULL,
    seeds_json TEXT NOT NULL,
    targets_json TEXT NOT NULL,
    status TEXT NOT NULL,
    created_at REAL NOT NULL,
    due_at REAL NOT NULL,
    started_at REAL,
    finished_at REAL,
    total INTEGER NOT NULL DEFAULT 0,
    done INTEGER NOT NULL DEFAULT 0,
    current_seed TEXT,
    last_status TEXT,
    success_json TEXT NOT NULL DEFAULT '[]',
    failed_json TEXT NOT NULL DEFAULT '[]',
    files_json TEXT NOT NULL DEFAULT '[]',
    abort_reason TEXT,
    error TEXT,
    note TEXT,
    recovered INTEGER NOT NULL DEFAULT 0,
    preflight_seconds REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_jobs_due ON jobs(status, due_at);
CREATE INDEX IF NOT EXISTS idx_jobs_created ON jobs(created_at DESC);
"""


class JobStore:
    def __init__(self, path: str):
        self.path = os.path.abspath(path)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        with self._connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)
            columns = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
            if "preflight_seconds" not in columns:
                conn.execute(
                    "ALTER TABLE jobs ADD COLUMN preflight_seconds REAL NOT NULL DEFAULT 0"
                )

    def _open(self):
        conn = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=15000")
        conn.execute("PRAGMA synchronous=NORMAL")
        return conn

    @contextmanager
    def _connection(self):
        conn = self._open()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _write(self, sql: str, params=(), retries: int = 6):
        last = None
        for attempt in range(retries):
            try:
                with self._connection() as conn:
                    conn.execute(sql, params)
                return
            except sqlite3.OperationalError as exc:
                message = str(exc).lower()
                if "readonly" not in message and "locked" not in message and "busy" not in message:
                    raise
                last = exc
                time.sleep(0.05 * (attempt + 1))
        raise last

    @staticmethod
    def _row_to_job(row) -> Job:
        current = row["current_seed"]
        return Job(
            id=row["id"],
            workflow=row["workflow"],
            out_dir=row["out_dir"],
            seeds=[int(x) for x in json.loads(row["seeds_json"])],
            targets=json.loads(row["targets_json"]),
            status=row["status"],
            created_at=float(row["created_at"]),
            due_at=float(row["due_at"]),
            started_at=row["started_at"],
            finished_at=row["finished_at"],
            total=int(row["total"] or 0),
            done=int(row["done"] or 0),
            current_seed=int(current) if current is not None else None,
            last_status=row["last_status"] or "",
            success=json.loads(row["success_json"] or "[]"),
            failed=json.loads(row["failed_json"] or "[]"),
            files=json.loads(row["files_json"] or "[]"),
            abort_reason=row["abort_reason"],
            error=row["error"],
            note=row["note"],
            recovered=bool(row["recovered"]),
            preflight_seconds=float(row["preflight_seconds"] or 0),
        )

    def insert(self, job: Job):
        self._write(
            """INSERT INTO jobs (
                id, workflow, out_dir, seeds_json, targets_json, status,
                created_at, due_at, started_at, finished_at, total, done,
                current_seed, last_status, success_json, failed_json,
                files_json, abort_reason, error, note, recovered, preflight_seconds
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                job.id, job.workflow, job.out_dir,
                json.dumps([str(s) for s in job.seeds]),
                json.dumps(job.targets, ensure_ascii=False),
                job.status, job.created_at, job.due_at,
                job.started_at, job.finished_at, job.total, job.done,
                None if job.current_seed is None else str(job.current_seed),
                job.last_status,
                json.dumps(job.success, ensure_ascii=False),
                json.dumps(job.failed, ensure_ascii=False),
                json.dumps(job.files, ensure_ascii=False),
                job.abort_reason, job.error, job.note, 1 if job.recovered else 0,
                job.preflight_seconds,
            ),
        )

    def get(self, job_id: str) -> Optional[Job]:
        with self._connection() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def list(self, limit: int = 30) -> List[Job]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_job(row) for row in rows]

    def update_progress(self, job_id: str, done: int, current_seed: Optional[int],
                        last_status: str):
        self._write(
            "UPDATE jobs SET done=?, current_seed=?, last_status=? WHERE id=?",
            (done, None if current_seed is None else str(current_seed), last_status, job_id),
        )

    def finish(self, job_id: str, status: str, success: List[Dict[str, Any]],
               failed: List[Dict[str, Any]], files: List[str],
               abort_reason: Optional[str], error: Optional[str],
               note: Optional[str] = None, preflight_seconds: float = 0.0):
        self._write(
            """UPDATE jobs SET status=?, finished_at=?, success_json=?,
               failed_json=?, files_json=?, abort_reason=?, error=?,
               note=COALESCE(?, note), preflight_seconds=?, done=? WHERE id=?""",
            (
                status, time.time(),
                json.dumps(success, ensure_ascii=False),
                json.dumps(failed, ensure_ascii=False),
                json.dumps(files, ensure_ascii=False),
                abort_reason, error, note, preflight_seconds,
                len(success) + len(failed), job_id,
            ),
        )

    def claim_next_due(self, now: float) -> Optional[Job]:
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """SELECT * FROM jobs
                   WHERE status IN ('queued','scheduled') AND due_at <= ?
                   ORDER BY due_at ASC, created_at ASC LIMIT 1""",
                (now,),
            ).fetchone()
            if row is None:
                conn.execute("ROLLBACK")
                return None
            conn.execute(
                "UPDATE jobs SET status='running', started_at=?, last_status='running' WHERE id=?",
                (now, row["id"]),
            )
            conn.execute("COMMIT")
            data = dict(row)
            data["status"] = "running"
            data["started_at"] = now
            return self._row_to_job(data)
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    def recover(self, now: Optional[float] = None, grace_seconds: int = 300) -> Dict[str, Any]:
        now = time.time() if now is None else now
        summary: Dict[str, Any] = {
            "running_failed": [],
            "requeued": [],
            "missed": [],
            "grace_seconds": grace_seconds,
        }
        conn = self._open()
        try:
            conn.execute("BEGIN IMMEDIATE")
            running = conn.execute(
                "SELECT id, workflow FROM jobs WHERE status='running'"
            ).fetchall()
            for row in running:
                conn.execute(
                    """UPDATE jobs SET status='failed', finished_at=?,
                       error=?, last_status='failed' WHERE id=?""",
                    (now, "工具在任务执行期间退出，执行状态未知，请检查输出目录后重跑", row["id"]),
                )
                summary["running_failed"].append({"id": row["id"], "workflow": row["workflow"]})

            expired = conn.execute(
                """SELECT id, workflow, due_at FROM jobs
                   WHERE status IN ('queued','scheduled') AND due_at <= ?
                   ORDER BY due_at ASC""",
                (now,),
            ).fetchall()
            for row in expired:
                overdue = max(0.0, now - float(row["due_at"]))
                if overdue <= grace_seconds:
                    conn.execute(
                        """UPDATE jobs SET status='queued', due_at=?,
                           recovered=1, note=? WHERE id=?""",
                        (now, "启动补跑：原计划时间已过 %d 秒，仍在宽限期内" % int(overdue), row["id"]),
                    )
                    summary["requeued"].append({"id": row["id"], "workflow": row["workflow"]})
                else:
                    conn.execute(
                        """UPDATE jobs SET status='missed', finished_at=?,
                           recovered=1, error=?, last_status='missed' WHERE id=?""",
                        (now, "计划时间已过 %d 分钟，未自动执行" % int(overdue // 60), row["id"]),
                    )
                    summary["missed"].append({"id": row["id"], "workflow": row["workflow"]})
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        return summary

    def counts(self) -> Dict[str, int]:
        with self._connection() as conn:
            rows = conn.execute(
                "SELECT status, COUNT(*) AS n FROM jobs GROUP BY status"
            ).fetchall()
        return {row["status"]: int(row["n"]) for row in rows}
