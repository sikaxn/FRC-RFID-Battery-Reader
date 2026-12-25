import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "overlay/opt/battery-tag-interface/app"
sys.path.insert(0, str(APP))

import battery
import server
import systemcore_state


class SystemcoreStateTests(unittest.TestCase):
    def test_enable_node_keeps_unknown_separate_from_disabled(self):
        with tempfile.TemporaryDirectory() as temp:
            node = Path(temp) / "enabledro"
            node.write_text("0\n")
            self.assertIs(systemcore_state.enabled_status(node)["enabled"], False)
            node.write_text("1\n")
            self.assertIs(systemcore_state.enabled_status(node)["enabled"], True)
            node.write_text("invalid\n")
            self.assertIsNone(systemcore_state.enabled_status(node)["enabled"])
            node.unlink()
            self.assertIsNone(systemcore_state.enabled_status(node)["enabled"])

    def test_robot_service_reports_process_state(self):
        from subprocess import CompletedProcess
        output = "MainPID=4016\nActiveState=active\nSubState=running\n"
        with patch.object(systemcore_state.subprocess, "run", return_value=CompletedProcess([], 0, output, "")):
            self.assertIs(systemcore_state.robot_service_status()["running"], True)
        output = "MainPID=0\nActiveState=inactive\nSubState=dead\n"
        with patch.object(systemcore_state.subprocess, "run", return_value=CompletedProcess([], 0, output, "")):
            self.assertIs(systemcore_state.robot_service_status()["running"], False)

    def test_clock_validity_uses_clock_valid_not_ntp_synced(self):
        payload = {"clock_valid": True, "clock_source": "rtc", "ntp_synced": False}
        with patch.object(systemcore_state, "urlopen", return_value=io.BytesIO(json.dumps(payload).encode())):
            self.assertIs(systemcore_state.clock_status()["valid"], True)
        payload["clock_valid"] = False
        payload["ntp_synced"] = True
        with patch.object(systemcore_state, "urlopen", return_value=io.BytesIO(json.dumps(payload).encode())):
            self.assertIs(systemcore_state.clock_status()["valid"], False)
        with patch.object(systemcore_state, "urlopen", return_value=io.BytesIO(b"{}")):
            self.assertIsNone(systemcore_state.clock_status()["valid"])

    def test_team_number_comes_from_systemcore_config(self):
        with patch.object(systemcore_state, "urlopen", return_value=io.BytesIO(b'{"team_number":9999}')):
            self.assertEqual(systemcore_state.team_status()["teamNumber"], 9999)
        with patch.object(systemcore_state, "urlopen", return_value=io.BytesIO(b'{"team_number":"9999"}')):
            self.assertIsNone(systemcore_state.team_status()["teamNumber"])

    def test_battery_timestamp_is_zero_until_clock_is_trusted(self):
        with patch.object(server.systemcore_state, "clock_status", return_value={"valid": None}):
            self.assertEqual(server.trusted_timestamp(), "0000000000")
        with patch.object(server.systemcore_state, "clock_status", return_value={"valid": False}):
            self.assertEqual(server.trusted_timestamp(), "0000000000")
        with patch.object(server.systemcore_state, "clock_status", return_value={"valid": True}), patch.object(server, "timestamp", return_value="2612241230"):
            self.assertEqual(server.trusted_timestamp(), "2612241230")
        record = battery.add_usage({"sn": "test"}, 1, when="0000000000")
        self.assertEqual(record["u"][0]["t"], "0000000000")


if __name__ == "__main__":
    unittest.main()
