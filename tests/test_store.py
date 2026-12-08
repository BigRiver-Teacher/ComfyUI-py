import os
import tempfile
import time
import unittest

from comfy_batch.models import Job
from comfy_batch.store import JobStore


def make_job(job_id="a", status="queued", due_at=None, seeds=None):
    now = time.time()
    return Job(
        id=job_id,
        workflow=r"D:\work\flow.json",
        out_dir=r"D:\work\out",
        seeds=seeds or [10, 11],
        targets=[["1", "seed"]],
        status=status,
        created_at=now,
        due_at=now if due_at is None else due_at,
        total=len(seeds or [10, 11]),
    )


class JobStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "jobs.sqlite3")

    def tearDown(self):
        self.tmp.cleanup()

    def test_persist_and_reload(self):
        store = JobStore(self.db)
        job = make_job(due_at=time.time() + 100, seeds=[367322932406570, 367322932406571])
        store.insert(job)

        reopened = JobStore(self.db)
        loaded = reopened.get("a")
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.seeds, [367322932406570, 367322932406571])
        self.assertEqual(loaded.status, "queued")
        data = loaded.to_dict()
        self.assertEqual(data["seed_range_text"], "367322932406570 – 367322932406571")
        self.assertEqual(data["seeds_text"][0], "367322932406570")

    def test_claim_due_is_atomic_and_single(self):
        store = JobStore(self.db)
        now = time.time()
        store.insert(make_job(status="scheduled", due_at=now - 1))
        claimed = store.claim_next_due(now)
        self.assertIsNotNone(claimed)
        self.assertEqual(claimed.status, "running")
        self.assertIsNone(store.claim_next_due(now))
        self.assertEqual(store.get("a").status, "running")

    def test_recover_running_missed_and_requeued(self):
        store = JobStore(self.db)
        now = time.time()
        store.insert(make_job("running", "running", now - 50))
        store.insert(make_job("missed", "scheduled", now - 3600))
        store.insert(make_job("requeue", "scheduled", now - 10, seeds=[12]))
        summary = store.recover(now=now, grace_seconds=300)

        self.assertEqual(len(summary["running_failed"]), 1)
        self.assertEqual(len(summary["missed"]), 1)
        self.assertEqual(len(summary["requeued"]), 1)
        self.assertEqual(store.get("running").status, "failed")
        self.assertEqual(store.get("missed").status, "missed")
        self.assertEqual(store.get("requeue").status, "queued")
        self.assertIn("宽限期", store.get("requeue").note)
        self.assertIn("未自动执行", store.get("missed").error)

    def test_finish_and_counts(self):
        store = JobStore(self.db)
        store.insert(make_job())
        store.update_progress("a", 1, 10, "success")
        store.finish(
            "a", "success",
            [{"seed": 10, "status": "success", "files": [r"D:\out\10.png"]}],
            [], [r"D:\out\10.png"], None, None,
        )
        job = store.get("a")
        self.assertEqual(job.status, "success")
        self.assertEqual(job.done, 1)
        self.assertEqual(len(job.files), 1)
        self.assertEqual(store.counts().get("success"), 1)


if __name__ == "__main__":
    unittest.main()
