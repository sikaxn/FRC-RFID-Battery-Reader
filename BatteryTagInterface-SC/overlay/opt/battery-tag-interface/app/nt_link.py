"""RobotPy NTCore link between this service and the optional robot driver."""
from __future__ import annotations

import json


class NtLink:
    def __init__(self):
        import ntcore

        self.instance = ntcore.NetworkTableInstance.create()
        self.instance.set_server("127.0.0.1", 6810)
        self.instance.start_client("BatteryTrackerService")
        self.state = self.instance.get_string_topic("/BatteryTracker/State").publish()
        self.driver = self.instance.get_string_topic("/BatteryTracker/Driver").subscribe("")
        self._last_driver = ""

    def connected(self) -> bool:
        return self.instance.is_connected()

    def publish_state(self, value: dict) -> None:
        self.state.set(json.dumps(value, separators=(",", ":"), ensure_ascii=False))

    def read_driver(self) -> dict | None:
        raw = self.driver.get()
        if not raw or raw == self._last_driver:
            return None
        self._last_driver = raw
        value = json.loads(raw)
        return value if isinstance(value, dict) else None

    def close(self):
        self.driver.close()
        self.state.close()
        self.instance.stop_client()
        type(self.instance).destroy(self.instance)
