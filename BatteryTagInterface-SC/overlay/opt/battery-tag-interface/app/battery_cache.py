"""Last validated battery record, independent of physical tag presence."""
from __future__ import annotations

import json
import os
from copy import deepcopy
from pathlib import Path
from threading import RLock


CACHE_PATH = Path(os.environ.get(
    "BATTERY_TAG_LAST_BATTERY_PATH", "/var/lib/battery-tag-interface/last-battery.json"))


class LastBatteryCache:
    def __init__(self, path: Path = CACHE_PATH):
        self.path = path
        self.lock = RLock()
        self._value = None
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            if (isinstance(saved, dict) and isinstance(saved.get("uid"), str)
                    and isinstance(saved.get("battery"), dict)
                    and isinstance(saved["battery"].get("sn"), str)
                    and isinstance(saved["battery"].get("fu"), str)
                    and type(saved["battery"].get("cc")) is int
                    and type(saved["battery"].get("n")) is int
                    and isinstance(saved["battery"].get("u"), list)):
                self._value = {"uid": saved["uid"], "battery": saved["battery"]}
        except (OSError, ValueError, TypeError):
            pass

    def snapshot(self) -> dict:
        with self.lock:
            return deepcopy(self._value) if self._value else {"uid": None, "battery": None}

    def observe(self, card: dict):
        """Cache only a validated read or completed write, including a new UID."""
        value = {"uid": card["uid"], "battery": deepcopy(card["battery"])}
        with self.lock:
            if value == self._value:
                return
            self._value = value
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temp = self.path.with_suffix(".tmp")
                temp.write_text(json.dumps(value, separators=(",", ":")) + "\n",
                                encoding="utf-8")
                os.replace(temp, self.path)
            except OSError:
                # A full or read-only data partition must not turn a tag read
                # or verified tag write into an apparent failure.
                pass
            finally:
                try:
                    self.path.with_suffix(".tmp").unlink(missing_ok=True)
                except OSError:
                    pass

    def forget_uid(self, uid: str):
        """An advanced raw write may have replaced this UID's battery data."""
        with self.lock:
            if not self._value or self._value["uid"] != uid:
                return
            self._value = None
            try:
                self.path.unlink(missing_ok=True)
            except OSError:
                pass

    def nt_state(self, current: dict | None, reader_uid: str | None) -> dict:
        chosen = current if current is not None else self.snapshot()
        return {"tagPresent": current is not None,
                "lastKnown": current is None and chosen["uid"] is not None,
                "readerUid": reader_uid,
                "uid": chosen["uid"], "battery": chosen["battery"]}
