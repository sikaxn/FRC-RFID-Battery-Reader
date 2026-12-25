"""Persistent desired battery records, coalesced by tag UID."""
from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from threading import RLock
from uuid import uuid4

QUEUE_PATH = Path(os.environ.get(
    "BATTERY_TAG_QUEUE_PATH", "/var/lib/battery-tag-interface/pending-writes.json"))


class WriteQueue:
    def __init__(self, path: Path = QUEUE_PATH):
        self.path = path
        self.lock = RLock()
        try:
            jobs = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            jobs = {}
        if not isinstance(jobs, dict) or any(not isinstance(job, dict) or
                job.get("uid") != key or not isinstance(job.get("id"), str) or
                not isinstance(job.get("expectedSerial"), str) or
                not isinstance(job.get("action"), str) or
                (job.get("record") is None and job.get("autoIntent") is None)
                for key, job in jobs.items()):
            raise ValueError("Invalid saved battery write queue")
        self.jobs = jobs

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        try:
            temp.write_text(json.dumps(self.jobs, separators=(",", ":")) + "\n",
                            encoding="utf-8")
            os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)

    def get(self, uid: str) -> dict | None:
        with self.lock:
            return deepcopy(self.jobs.get(uid))

    def count(self) -> int:
        with self.lock:
            return len(self.jobs)

    def replace_manual(self, uid: str, expected_serial: str, record: dict,
                       action: str) -> dict:
        with self.lock:
            previous = self.jobs.get(uid)
            job = {"id": uuid4().hex, "uid": uid,
                   "expectedSerial": previous["expectedSerial"] if previous else expected_serial,
                   "record": deepcopy(record), "action": action,
                   "autoIntent": previous.get("autoIntent") if previous else None}
            self.jobs[uid] = job
            self._save()
            return deepcopy(job)

    def submit_auto(self, intent: dict) -> bool:
        uid = intent["uid"]
        with self.lock:
            previous = self.jobs.get(uid)
            if previous and previous.get("autoIntent") == intent:
                return False
            job = {"id": uuid4().hex, "uid": uid,
                   "expectedSerial": previous["expectedSerial"] if previous else intent["serial"],
                   "record": previous.get("record") if previous else None,
                   "action": "Automatic usage write", "autoIntent": deepcopy(intent)}
            self.jobs[uid] = job
            self._save()
            return previous is None

    def remove(self, uid: str, job_id: str | None = None) -> bool:
        with self.lock:
            existing = self.jobs.get(uid)
            if existing is None or (job_id is not None and existing["id"] != job_id):
                return False
            del self.jobs[uid]
            self._save()
            return True
