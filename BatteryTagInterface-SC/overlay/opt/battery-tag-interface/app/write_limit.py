"""One high-level NFC write attempt per ten seconds, across service restarts."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from threading import Lock
from time import monotonic, time

LIMIT_PATH = Path(os.environ.get(
    "BATTERY_TAG_WRITE_LIMIT_PATH", "/var/lib/battery-tag-interface/write-limit.json"))
BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")


class WriteRateLimited(Exception):
    def __init__(self, remaining: float):
        self.retry_after_seconds = max(1, math.ceil(remaining))
        super().__init__(f"NFC writes are limited to one every 10 seconds; retry in {self.retry_after_seconds} seconds")


class WriteLimiter:
    def __init__(self, path: Path = LIMIT_PATH, interval: float = 10.0,
                 boot_id_path: Path = BOOT_ID_PATH):
        self.path = path
        self.interval = interval
        self.lock = Lock()
        self.started = monotonic()
        try:
            self.boot_id = boot_id_path.read_text(encoding="ascii").strip()
        except OSError:
            self.boot_id = "unknown"
        try:
            self.last = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            self.last = None
        except (OSError, ValueError):
            self.last = {"bootId": "unknown", "monotonic": self.started,
                         "wallTime": time()}
        if self.last is not None and (not isinstance(self.last, dict) or
                not isinstance(self.last.get("monotonic"), (int, float)) or
                not isinstance(self.last.get("wallTime"), (int, float))):
            self.last = {"bootId": "unknown", "monotonic": self.started,
                         "wallTime": time()}
        self.history = self.last.get("history", [self.last]) if self.last else []
        if not isinstance(self.history, list):
            self.history = []

    def _count_unlocked(self) -> int:
        now = monotonic()
        self.history = [entry for entry in self.history if isinstance(entry, dict)
                        and entry.get("bootId") == self.boot_id
                        and isinstance(entry.get("monotonic"), (int, float))
                        and 0 <= now - entry["monotonic"] < 60]
        return len(self.history)

    def count_last_minute(self) -> int:
        with self.lock:
            return self._count_unlocked()

    def _remaining_unlocked(self) -> float:
        if not self.last:
            return 0.0
        if self.last.get("bootId") == self.boot_id:
            elapsed = monotonic() - self.last["monotonic"]
        else:
            # The wall clock may jump after a reboot; wait a full interval here.
            elapsed = monotonic() - self.started
        return max(0.0, self.interval - max(0.0, elapsed))

    def remaining(self) -> float:
        with self.lock:
            return self._remaining_unlocked()

    def reserve(self):
        with self.lock:
            remaining = self._remaining_unlocked()
            if remaining > 0:
                raise WriteRateLimited(remaining)
            stamp = {"bootId": self.boot_id, "monotonic": monotonic(), "wallTime": time()}
            self._count_unlocked()
            self.history.append(stamp.copy())
            stamp["history"] = self.history.copy()
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(stamp) + "\n", encoding="utf-8")
            os.replace(temp, self.path)
            self.last = stamp
            return len(self.history)
