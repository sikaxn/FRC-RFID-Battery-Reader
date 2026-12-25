"""In-process diagnostics for the tag interface."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from threading import Lock
from time import monotonic


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RuntimeStatus:
    def __init__(self):
        self._lock = Lock()
        self._events = deque(maxlen=100)
        self._observed = {}
        self._next_id = 1
        self._started = monotonic()
        self.auth_failures = 0
        self.successful_writes = 0
        self.last_write = None
        self.write_in_progress = False
        self.event("info", "Service started", "service")

    def event(self, level: str, message: str, component: str):
        with self._lock:
            self._events.appendleft({"id": self._next_id, "time": utc_now(),
                                     "level": level, "message": message, "component": component})
            self._next_id += 1

    def observe(self, key: str, value, message: str | None, component: str = "system"):
        with self._lock:
            previous = self._observed.get(key, object())
            self._observed[key] = value
        if previous != value and message:
            self.event("info", message, component)

    def authentication_failure(self, error: Exception):
        with self._lock:
            self.auth_failures += 1
        self.event("warning", str(error), "reader")

    def begin_write(self, action: str):
        with self._lock:
            self.write_in_progress = True
        self.event("info", f"{action} started", "tag")

    def finish_write(self, action: str, error: Exception | None = None):
        with self._lock:
            self.write_in_progress = False
            if error is None:
                self.successful_writes += 1
            self.last_write = {"status": "success" if error is None else "failed",
                               "time": utc_now(), "action": action,
                               "error": None if error is None else str(error)}
        self.event("success" if error is None else "error",
                   f"{action} completed" if error is None else f"{action} failed: {error}", "tag")

    def snapshot(self, version: str) -> dict:
        with self._lock:
            return {"version": version, "uptimeSeconds": round(monotonic() - self._started),
                    "authFailures": self.auth_failures, "successfulWrites": self.successful_writes,
                    "lastWrite": self.last_write, "writeInProgress": self.write_in_progress,
                    "sessionId": None, "sessionEnergyKj": None, "instantPowerW": None,
                    "pendingWrite": False, "automaticTracking": False,
                    "powerDistribution": None, "javaDriverConnected": None}

    def events(self) -> list[dict]:
        with self._lock:
            return list(self._events)
