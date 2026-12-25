"""Lock battery writes to one tag UID for each SystemCore boot."""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import RLock

BOOT_TAG_PATH = Path(os.environ.get(
    "BATTERY_TAG_BOOT_LOCK_PATH", "/var/lib/battery-tag-interface/boot-tag.json"))
BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")


class TagSwappedError(Exception):
    def __init__(self, expected: str, actual: str):
        self.expected = expected
        self.actual = actual
        super().__init__(f"Battery tag swapped since boot: expected UID {expected}, "
                         f"found {actual}. Use 'Use this tag' to override before writing")


class BootTagGuard:
    def __init__(self, path: Path = BOOT_TAG_PATH,
                 boot_id_path: Path = BOOT_ID_PATH):
        self.path = path
        self.lock = RLock()
        try:
            self.boot_id = boot_id_path.read_text(encoding="ascii").strip()
        except OSError:
            self.boot_id = "unknown"
        self.expected_uid = None
        self.expected_serial = None
        self.current_uid = None
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if (saved.get("bootId") == self.boot_id
                    and isinstance(saved.get("uid"), str)
                    and isinstance(saved.get("serial"), str)):
                self.expected_uid = saved["uid"]
                self.expected_serial = saved["serial"]
        except (FileNotFoundError, OSError, ValueError, AttributeError):
            pass

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        try:
            temp.write_text(json.dumps({"bootId": self.boot_id,
                                        "uid": self.expected_uid,
                                        "serial": self.expected_serial}) + "\n",
                            encoding="utf-8")
            os.replace(temp, self.path)
        finally:
            temp.unlink(missing_ok=True)

    def observe_uid(self, uid: str | None):
        with self.lock:
            self.current_uid = uid

    def observe_valid(self, uid: str, serial: str):
        with self.lock:
            self.current_uid = uid
            if self.expected_uid is None:
                self.expected_uid = uid
                self.expected_serial = serial
                self._save()

    def require(self, uid: str):
        with self.lock:
            if self.expected_uid is None:
                raise RuntimeError("Battery tag identity has not been established")
            if uid != self.expected_uid:
                raise TagSwappedError(self.expected_uid, uid)

    def override(self, uid: str, serial: str) -> bool:
        with self.lock:
            changed = self.expected_uid != uid
            self.expected_uid = uid
            self.expected_serial = serial
            self.current_uid = uid
            self._save()
            return changed

    def update_serial(self, uid: str, serial: str):
        with self.lock:
            if self.expected_uid == uid and self.expected_serial != serial:
                self.expected_serial = serial
                self._save()

    def status(self) -> dict:
        with self.lock:
            return {"expectedTagUid": self.expected_uid,
                    "currentTagUid": self.current_uid,
                    "tagSwapped": bool(self.expected_uid and self.current_uid and
                                       self.expected_uid != self.current_uid)}
