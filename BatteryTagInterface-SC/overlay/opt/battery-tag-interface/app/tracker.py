"""Automatic battery sessions with no dependency on a CAN data source."""
from __future__ import annotations

import json
import math
import os
from pathlib import Path
from threading import RLock
from time import monotonic

SESSION_PATH = Path(os.environ.get(
    "BATTERY_TAG_SESSION_PATH", "/var/lib/battery-tag-interface/session.json"))
DRIVER_TIMEOUT = 3.0
PERSIST_INTERVAL = 5.0


def measurement(value, name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise ValueError(f"{name} must be a number or null")
    value = float(value)
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and nonnegative")
    return value


class Tracker:
    def __init__(self, path: Path = SESSION_PATH):
        self.path = path
        self.lock = RLock()
        self.session = None
        if path.exists():
            saved = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(saved, dict) or not all(
                    key in saved for key in ("uid", "serial", "id", "when", "pending")):
                raise ValueError("Invalid saved battery session")
            self.session = saved
        self._last_persist = monotonic()
        self._retry_after = 0.0
        self._driver_last_seen = None
        self._driver_run_id = None
        self._driver_sequence = -1
        self._driver_voltage = None
        self._driver_power = None
        self._energy_data_available = False

    def _save(self, force: bool = False):
        now = monotonic()
        if not force and now - self._last_persist < PERSIST_INTERVAL:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.session is None:
            self.path.unlink(missing_ok=True)
        else:
            temp = self.path.with_suffix(".tmp")
            temp.write_text(json.dumps(self.session, separators=(",", ":")) + "\n",
                            encoding="utf-8")
            os.replace(temp, self.path)
        self._last_persist = now

    def accept_driver(self, data: dict, enabled: bool | None) -> bool:
        """Accept one fresh robot NT sample. A cumulative counter can reset on redeploy."""
        if data.get("protocol") != 1:
            raise ValueError("Unsupported Java driver protocol")
        run_id, sequence = data.get("runId"), data.get("seq")
        if not isinstance(run_id, str) or not 1 <= len(run_id) <= 64:
            raise ValueError("Invalid Java driver run ID")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
            raise ValueError("Invalid Java driver sequence")
        voltage = measurement(data.get("voltageV"), "voltageV")
        power = measurement(data.get("powerW"), "powerW")
        energy = measurement(data.get("energyKj"), "energyKj")
        now = monotonic()
        with self.lock:
            if run_id == self._driver_run_id and sequence <= self._driver_sequence:
                return False
            previous_run_id = self._driver_run_id
            self._driver_run_id = run_id
            self._driver_sequence = sequence
            previous_seen = self._driver_last_seen
            self._driver_last_seen = now
            self._driver_voltage = voltage
            self._driver_power = power
            self._energy_data_available = power is not None or energy is not None
            session = self.session
            if session is not None and session["pending"] and enabled is True:
                if power is not None or energy is not None:
                    session["energyMeasured"] = True
                if voltage is not None and voltage > 0:
                    current = session.get("minimumVoltageV")
                    session["minimumVoltageV"] = min(current, voltage) if current else voltage
                if energy is not None:
                    if session.get("driverRunId") != run_id:
                        session["driverRunId"] = run_id
                        session["driverEnergyLast"] = energy
                    else:
                        previous = session.get("driverEnergyLast")
                        previous = energy if previous is None else previous
                        session["energyKj"] += max(0.0, energy - previous)
                        session["driverEnergyLast"] = energy
                elif power is not None and previous_seen is not None:
                    elapsed = now - previous_seen
                    if 0 < elapsed <= DRIVER_TIMEOUT and previous_run_id == run_id:
                        session["energyKj"] += power * elapsed / 1000.0
                self._save()
            return True

    def observe(self, card: dict | None, enabled: bool | None,
                automatic: bool, write_on_disable: bool, when: str) -> dict | None:
        """Return a pending session that is safe to commit to the present tag."""
        with self.lock:
            if not automatic or enabled is None:
                return None
            card_uid = card.get("uid") if card else None
            if self.session and card_uid and card_uid != self.session["uid"]:
                if not self.session["pending"]:
                    self.session = None
                    self._save(force=True)
                else:
                    return None
            if enabled is True and card and card.get("battery", {}).get("sn"):
                if self.session is None:
                    record = card["battery"]
                    next_id = max((entry["i"] for entry in record["u"]), default=0) + 1
                    self.session = {"uid": card_uid, "serial": record["sn"],
                                    "id": next_id, "when": when, "energyKj": 0.0,
                                    "minimumVoltageV": None, "pending": True,
                                    "driverRunId": None, "driverEnergyLast": None,
                                    "energyMeasured": False}
                    self._save(force=True)
                elif not self.session["pending"]:
                    self.session["pending"] = True
                    self._save(force=True)
            if self.session and self.session["when"] == "0000000000" and when != "0000000000":
                self.session["when"] = when
                self._save(force=True)
            if (enabled is False and write_on_disable and self.session and self.session["pending"]
                    and card_uid == self.session["uid"]
                    and monotonic() >= self._retry_after):
                return self.session.copy()
            return None

    def committed(self, session_id: int, serial: str | None = None):
        with self.lock:
            if self.session and self.session["id"] == session_id:
                self.session["pending"] = False
                if serial is not None:
                    self.session["serial"] = serial
                self._retry_after = 0.0
                self._save(force=True)

    def failed(self):
        with self.lock:
            self._retry_after = monotonic() + 5.0

    def pending(self) -> bool:
        with self.lock:
            return bool(self.session and self.session["pending"])

    def status(self, automatic: bool) -> dict:
        with self.lock:
            session = self.session or {}
            driver = self._driver_last_seen is not None and monotonic() - self._driver_last_seen <= DRIVER_TIMEOUT
            return {"automaticTracking": automatic,
                    "sessionId": session.get("id"),
                    "sessionEnergyKj": round(session["energyKj"], 2) if session else None,
                    "minimumVoltageV": session.get("minimumVoltageV"),
                    "pendingWrite": bool(session.get("pending")),
                    "instantPowerW": self._driver_power if driver else None,
                    "liveVoltageV": self._driver_voltage if driver else None,
                    "energyDataAvailable": bool(session.get("energyMeasured") or
                                                (self._energy_data_available and driver)),
                    "javaDriverConnected": (driver if self._driver_last_seen is not None else None)}
