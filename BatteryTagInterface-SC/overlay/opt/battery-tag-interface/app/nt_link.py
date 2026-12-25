"""Typed NT4 topics and optional JSON exchange with the robot program."""
from __future__ import annotations

import json


ROOT = "/BatteryTracker"
MISSING_NUMBER = -1.0


class NtLink:
    def __init__(self):
        import ntcore

        self.instance = ntcore.NetworkTableInstance.create()
        self.instance.set_server("127.0.0.1", 6810)
        self.instance.start_client("BatteryTrackerService")
        self.state = self.instance.get_string_topic(f"{ROOT}/State").publish()
        self.driver = self.instance.get_string_topic(f"{ROOT}/Driver").subscribe("")
        self._last_driver = ""
        self._last_typed_driver = None

        self.typed_state = {}
        for name, kind in (
            ("Service/Version", "string"), ("Service/Protocol", "integer"),
            ("Service/PendingWrite", "boolean"),
            ("Service/QueuedWrite", "boolean"),
            ("Service/WriteInProgress", "boolean"),
            ("Service/DriverVersionMismatch", "boolean"),
            ("Service/TagSwapped", "boolean"),
            ("Service/RecoveryConflict", "string"),
            ("Tag/Present", "boolean"), ("Tag/LastKnown", "boolean"),
            ("Tag/ReaderUID", "string"), ("Tag/UID", "string"),
            ("Tag/SerialNumber", "string"), ("Tag/FirstUseUtc", "string"),
            ("Tag/ChargeCycles", "integer"), ("Tag/StatusCode", "integer"),
            ("Tag/UsageCount", "integer"),
            ("Session/Id", "integer"), ("Session/EnergyKj", "double"),
            ("Session/MinimumVoltageV", "double"),
            ("Session/InstantPowerW", "double"),
            ("Session/LiveVoltageV", "double"),
        ):
            topic = getattr(self.instance, f"get_{kind}_topic")(f"{ROOT}/{name}")
            self.typed_state[name] = topic.publish()

        self.typed_driver = {}
        for name, kind, default in (
            ("Version", "string", ""), ("RunId", "string", ""),
            ("Sequence", "integer", -1),
            ("VoltageV", "double", MISSING_NUMBER),
            ("PowerW", "double", MISSING_NUMBER),
            ("EnergyKj", "double", MISSING_NUMBER),
            ("EnergyStartsAtZero", "boolean", False),
        ):
            topic = getattr(self.instance, f"get_{kind}_topic")(f"{ROOT}/Driver/{name}")
            self.typed_driver[name] = topic.subscribe(default)

    def connected(self) -> bool:
        return self.instance.is_connected()

    def publish_state(self, value: dict) -> None:
        battery = value.get("battery") or {}
        service = value.get("service") or {}
        fields = {
            "Service/Version": str(value.get("version") or ""),
            "Service/Protocol": int(value.get("protocol") or 0),
            "Service/PendingWrite": bool(service.get("pendingWrite")),
            "Service/QueuedWrite": bool(service.get("queuedWrite")),
            "Service/WriteInProgress": bool(service.get("writeInProgress")),
            "Service/DriverVersionMismatch": bool(service.get("driverVersionMismatch")),
            "Service/TagSwapped": bool(service.get("tagSwapped")),
            "Service/RecoveryConflict": str(service.get("recoveryConflict") or ""),
            "Tag/Present": bool(value.get("tagPresent")),
            "Tag/LastKnown": bool(value.get("lastKnown")),
            "Tag/ReaderUID": str(value.get("readerUid") or ""),
            "Tag/UID": str(value.get("uid") or ""),
            "Tag/SerialNumber": str(battery.get("sn") or ""),
            "Tag/FirstUseUtc": str(battery.get("fu") or ""),
            "Tag/ChargeCycles": int(battery.get("cc", -1)),
            "Tag/StatusCode": int(battery.get("n", -1)),
            "Tag/UsageCount": len(battery.get("u") or []) if battery else -1,
            "Session/Id": int(service["sessionId"]) if service.get("sessionId") is not None else -1,
            "Session/EnergyKj": self._number(service.get("sessionEnergyKj")),
            "Session/MinimumVoltageV": self._number(service.get("minimumVoltageV")),
            "Session/InstantPowerW": self._number(service.get("instantPowerW")),
            "Session/LiveVoltageV": self._number(service.get("liveVoltageV")),
        }
        for name, field in fields.items():
            self.typed_state[name].set(field)
        self.state.set(json.dumps(value, separators=(",", ":"), ensure_ascii=False))

    @staticmethod
    def _number(value) -> float:
        return MISSING_NUMBER if value is None else float(value)

    def read_driver(self) -> dict | None:
        run_id = self.typed_driver["RunId"].get()
        sequence = self.typed_driver["Sequence"].get()
        marker = (run_id, sequence)
        if run_id and sequence >= 0 and marker != self._last_typed_driver:
            self._last_typed_driver = marker
            sample = {"protocol": 1, "driverVersion": self.typed_driver["Version"].get(),
                      "runId": run_id, "seq": sequence}
            for field, topic in (("voltageV", "VoltageV"),
                                 ("powerW", "PowerW"), ("energyKj", "EnergyKj")):
                measured = self.typed_driver[topic].get()
                if measured >= 0:
                    sample[field] = measured
            if self.typed_driver["EnergyStartsAtZero"].get():
                sample["energyStartsAtZero"] = True
            return sample

        raw = self.driver.get()
        if not raw or raw == self._last_driver:
            return None
        self._last_driver = raw
        value = json.loads(raw)
        return value if isinstance(value, dict) else None

    def close(self):
        for subscription in self.typed_driver.values():
            subscription.close()
        for publisher in self.typed_state.values():
            publisher.close()
        self.driver.close()
        self.state.close()
        self.instance.stop_client()
        type(self.instance).destroy(self.instance)
