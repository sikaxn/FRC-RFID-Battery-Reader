"""Persistent settings that have an implementation in the current service."""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import Lock

DEFAULTS = {"readerSelection": "auto", "verifyWrites": True, "logging": "normal",
            "operatingMode": "management", "writeOnDisable": True,
            "writeOnBoot": False, "enforceDriverVersion": True}
SETTINGS_PATH = Path(os.environ.get("BATTERY_TAG_SETTINGS_PATH", "/var/lib/battery-tag-interface/settings.json"))


class SettingsStore:
    def __init__(self, path: Path = SETTINGS_PATH):
        self.path = path
        self._lock = Lock()
        self._settings = DEFAULTS.copy()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            self._settings.update(self.validate(data))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError) as exc:
            print(f"Ignoring invalid battery tag settings: {exc}", flush=True)

    @staticmethod
    def validate(data) -> dict:
        if not isinstance(data, dict) or set(data) - set(DEFAULTS):
            raise ValueError("Settings contain unsupported fields")
        data = {**DEFAULTS, **data}
        reader = data["readerSelection"]
        if not isinstance(reader, str) or not reader or len(reader) > 128 or any(ord(c) < 32 for c in reader):
            raise ValueError("Invalid reader selection")
        if not isinstance(data["verifyWrites"], bool):
            raise ValueError("verifyWrites must be a boolean")
        if data["logging"] not in ("normal", "debug"):
            raise ValueError("logging must be normal or debug")
        if data["operatingMode"] not in ("management", "automatic"):
            raise ValueError("operatingMode must be management or automatic")
        if not isinstance(data["writeOnDisable"], bool):
            raise ValueError("writeOnDisable must be a boolean")
        if not isinstance(data["writeOnBoot"], bool):
            raise ValueError("writeOnBoot must be a boolean")
        if not isinstance(data["enforceDriverVersion"], bool):
            raise ValueError("enforceDriverVersion must be a boolean")
        return {key: data[key] for key in DEFAULTS}

    def get(self) -> dict:
        with self._lock:
            return self._settings.copy()

    def save(self, data) -> dict:
        settings = self.validate(data)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix(".tmp")
        with self._lock:
            try:
                temp.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
                os.replace(temp, self.path)
            finally:
                temp.unlink(missing_ok=True)
            self._settings = settings
            return settings.copy()


STORE = SettingsStore()
