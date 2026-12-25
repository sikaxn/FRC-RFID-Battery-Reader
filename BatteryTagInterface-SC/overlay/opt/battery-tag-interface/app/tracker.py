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
BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")
DRIVER_TIMEOUT = 3.0
PERSIST_INTERVAL = 5.0


class DriverVersionMismatch(ValueError):
    def __init__(self, expected: str, actual: object):
        self.expected = expected
        self.actual = actual
        super().__init__(f"Robot driver version {actual!r} does not match Battery Tracker "
                         f"service {expected!r}. Deploy the matching WPILib example")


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
    def __init__(self, path: Path = SESSION_PATH, boot_id_path: Path = BOOT_ID_PATH):
        self.path = path
        self.lock = RLock()
        self.session = None
        try:
            self.boot_id = boot_id_path.read_text(encoding="ascii").strip()
        except OSError:
            self.boot_id = "unknown"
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
        self._driver_energy_total = None
        self._driver_zero_origin = False
        self._driver_disabled_energy = None
        self._energy_data_available = False
        self._driver_reported_version = None
        self._driver_version_mismatch = False
        self._recovery_conflict = None
        self._unreported_recovery_conflict = None

    @staticmethod
    def _latest_usage(record: dict) -> dict | None:
        usage = record["u"]
        return usage[-1] if usage else None

    def _recovery_matches(self, record: dict) -> bool:
        latest = self._latest_usage(record)
        latest_id = latest["i"] if latest else 0
        session_id = self.session["id"]
        expected_ids = ({session_id} if self.session.get("entryWritten") else
                        {session_id - 1, session_id})
        return latest_id in expected_ids and (latest_id != session_id or latest["d"] == 1)

    def _skip_recovery(self, record: dict):
        latest = self._latest_usage(record)
        latest_id = latest["i"] if latest else 0
        self._recovery_conflict = (
            f"Battery may have been used elsewhere: latest usage ID {latest_id} "
            f"does not match pending boot entry {self.session['id']}. "
            "Skipped recovery of the previous boot")
        self._unreported_recovery_conflict = self._recovery_conflict
        self.session = None
        self._save(force=True)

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

    def accept_driver(self, data: dict, enabled: bool | None,
                      expected_version: str | None) -> bool:
        """Accept one fresh robot NT sample. A cumulative counter can reset on redeploy."""
        if data.get("protocol") != 1:
            raise ValueError("Unsupported robot driver protocol")
        reported_version = data.get("driverVersion")
        if not isinstance(reported_version, str):
            reported_version = None
        with self.lock:
            self._driver_reported_version = reported_version
            self._driver_version_mismatch = (expected_version is not None
                                             and reported_version != expected_version)
        if expected_version is not None and reported_version != expected_version:
            raise DriverVersionMismatch(expected_version, reported_version)
        run_id, sequence = data.get("runId"), data.get("seq")
        if not isinstance(run_id, str) or not 1 <= len(run_id) <= 64:
            raise ValueError("Invalid robot driver run ID")
        if isinstance(sequence, bool) or not isinstance(sequence, int) or sequence < 0:
            raise ValueError("Invalid robot driver sequence")
        voltage = measurement(data.get("voltageV"), "voltageV")
        power = measurement(data.get("powerW"), "powerW")
        energy = measurement(data.get("energyKj"), "energyKj")
        zero_origin = data.get("energyStartsAtZero", False)
        if type(zero_origin) is not bool:
            raise ValueError("energyStartsAtZero must be a boolean")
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
            self._driver_energy_total = energy
            self._driver_zero_origin = zero_origin
            if enabled is False and energy is not None:
                self._driver_disabled_energy = (run_id, energy)
            self._energy_data_available = power is not None or energy is not None
            session = self.session
            if (session is not None and session["pending"] and enabled is True
                    and session.get("bootId") == self.boot_id):
                if power is not None or energy is not None:
                    session["energyMeasured"] = True
                if voltage is not None and voltage > 0:
                    current = session.get("minimumVoltageV")
                    session["minimumVoltageV"] = min(current, voltage) if current else voltage
                if energy is not None:
                    if session.get("driverRunId") != run_id:
                        baseline = energy
                        if zero_origin:
                            disabled = self._driver_disabled_energy
                            baseline = disabled[1] if disabled and disabled[0] == run_id else 0.0
                        session["energyKj"] += max(0.0, energy - baseline)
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
                automatic: bool, write_on_disable: bool, when: str,
                write_on_boot: bool = False) -> dict | None:
        """Return a pending session that is safe to commit to the present tag."""
        with self.lock:
            if not automatic or enabled is None:
                return None
            card_uid = card.get("uid") if card else None
            if self.session and card_uid and card_uid != self.session["uid"]:
                if not (self.session["pending"] or self.session.get("bootPlaceholderPending")):
                    self.session = None
                    self._save(force=True)
                else:
                    return None
            if self.session and self.session.get("bootId") != self.boot_id:
                # Finish the previous boot's entry before allocating this boot's ID.
                # A hard power cut can happen before either its initial or final write.
                if self.session["pending"] or self.session.get("bootPlaceholderPending"):
                    if card_uid == self.session["uid"] and card:
                        if not self._recovery_matches(card["battery"]):
                            self._skip_recovery(card["battery"])
                    if self.session is not None:
                        if (enabled is not False or card_uid != self.session["uid"]
                                or monotonic() < self._retry_after):
                            return None
                        if self.session["pending"]:
                            return {**self.session, "phase": "final", "recovery": True}
                        return {"uid": self.session["uid"], "serial": self.session["serial"],
                                "id": self.session["id"], "when": "0000000000",
                                "energyKj": 0.0, "minimumVoltageV": None,
                                "phase": "initial", "bootId": self.session.get("bootId"),
                                "recovery": True}
                if self.session is not None:
                    self.session = None
                    self._save(force=True)
            if card and card.get("battery", {}).get("sn"):
                if self.session is None and (enabled is True or write_on_boot):
                    record = card["battery"]
                    next_id = max((entry["i"] for entry in record["u"]), default=0) + 1
                    self.session = {"uid": card_uid, "serial": record["sn"],
                                    "id": next_id,
                                    "when": when if enabled is True else "0000000000",
                                    "energyKj": 0.0, "minimumVoltageV": None,
                                    "pending": enabled is True,
                                    "bootPlaceholderPending": write_on_boot,
                                    "entryWritten": False,
                                    "bootId": self.boot_id, "hasEnabled": enabled is True,
                                    "driverRunId": None, "driverEnergyLast": None,
                                    "energyMeasured": False}
                    if (enabled is True and self._driver_zero_origin
                            and self._driver_energy_total is not None
                            and self._driver_last_seen is not None
                            and monotonic() - self._driver_last_seen <= DRIVER_TIMEOUT):
                        disabled = self._driver_disabled_energy
                        baseline = (disabled[1] if disabled and
                                    disabled[0] == self._driver_run_id else 0.0)
                        self.session["energyKj"] = max(0.0, self._driver_energy_total - baseline)
                        self.session["driverRunId"] = self._driver_run_id
                        self.session["driverEnergyLast"] = self._driver_energy_total
                        self.session["energyMeasured"] = True
                    self._save(force=True)
                elif self.session and enabled is True:
                    if not self.session["pending"]:
                        self.session["pending"] = True
                        self.session["hasEnabled"] = True
                        if self.session["when"] == "0000000000":
                            self.session["when"] = when
                        self._save(force=True)
            if (self.session and self.session["when"] == "0000000000"
                    and self.session.get("hasEnabled", True) and when != "0000000000"):
                self.session["when"] = when
                self._save(force=True)
            if (enabled is False and write_on_disable and self.session and self.session["pending"]
                    and card_uid == self.session["uid"]
                    and monotonic() >= self._retry_after):
                return {**self.session, "phase": "final"}
            if (enabled is False and write_on_boot and self.session
                    and self.session.get("bootPlaceholderPending")
                    and card_uid == self.session["uid"]
                    and monotonic() >= self._retry_after):
                return {"uid": self.session["uid"], "serial": self.session["serial"],
                        "id": self.session["id"], "when": "0000000000",
                        "energyKj": 0.0, "minimumVoltageV": None,
                        "phase": "initial", "bootId": self.session.get("bootId")}
            return None

    def committed(self, session_id: int, serial: str | None = None,
                  phase: str = "final"):
        with self.lock:
            if self.session and self.session["id"] == session_id:
                self.session["entryWritten"] = True
                if phase == "initial":
                    self.session["bootPlaceholderPending"] = False
                else:
                    self.session["pending"] = False
                    self.session["bootPlaceholderPending"] = False
                if serial is not None:
                    self.session["serial"] = serial
                self._retry_after = 0.0
                self._save(force=True)

    def failed(self):
        with self.lock:
            self._retry_after = monotonic() + 5.0

    def reset_for_tag_override(self):
        with self.lock:
            self.session = None
            self._retry_after = 0.0
            self._recovery_conflict = None
            self._unreported_recovery_conflict = None
            self._save(force=True)

    def take_recovery_conflict(self) -> str | None:
        with self.lock:
            conflict = self._unreported_recovery_conflict
            self._unreported_recovery_conflict = None
            return conflict

    def owns_intent(self, intent: dict) -> bool:
        with self.lock:
            session = self.session
            return bool(session and session["uid"] == intent.get("uid")
                        and session["id"] == intent.get("id")
                        and (intent.get("bootId") is None
                             or session.get("bootId") == intent["bootId"]))

    def validate_recovery(self, intent: dict, record: dict) -> bool:
        with self.lock:
            if not self.owns_intent(intent):
                return False
            if intent.get("recovery") and not self._recovery_matches(record):
                self._skip_recovery(record)
                return False
            return True

    def pending(self) -> bool:
        with self.lock:
            return bool(self.session and (self.session["pending"] or
                                          self.session.get("bootPlaceholderPending")))

    def status(self, automatic: bool) -> dict:
        with self.lock:
            session = self.session or {}
            driver = self._driver_last_seen is not None and monotonic() - self._driver_last_seen <= DRIVER_TIMEOUT
            return {"automaticTracking": automatic,
                    "sessionId": session.get("id"),
                    "sessionEnergyKj": round(session["energyKj"], 2) if session else None,
                    "minimumVoltageV": session.get("minimumVoltageV"),
                    "pendingWrite": bool(session.get("pending") or
                                         session.get("bootPlaceholderPending")),
                    "instantPowerW": self._driver_power if driver else None,
                    "liveVoltageV": self._driver_voltage if driver else None,
                    "energyDataAvailable": bool(session.get("energyMeasured") or
                                                (self._energy_data_available and driver)),
                    "javaDriverConnected": (driver if self._driver_last_seen is not None else None),
                    "driverReportedVersion": self._driver_reported_version,
                    "driverVersionMismatch": self._driver_version_mismatch,
                    "recoveryConflict": self._recovery_conflict}
