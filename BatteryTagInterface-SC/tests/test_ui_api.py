import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "overlay/opt/battery-tag-interface/app"
sys.path.insert(0, str(APP))

import server
from settings import SettingsStore


class UiApiTests(unittest.TestCase):
    def test_manual_writes_reject_enabled_and_unknown_robot_state(self):
        for enabled, status in ((True, 409), (None, 503)):
            with self.subTest(enabled=enabled), patch.object(server.systemcore_state, "enabled_status", return_value={"enabled": enabled}):
                with self.assertRaises(server.ApiError) as caught:
                    server.manual_write_allowed()
                self.assertEqual(caught.exception.status, status)
        with patch.object(server.systemcore_state, "enabled_status", return_value={"enabled": False}):
            server.manual_write_allowed()

    def test_battery_write_requires_matching_readback(self):
        record = {"sn": "A0025", "fu": "2612241230", "cc": 0, "n": 0, "u": []}
        card = object()
        with patch.object(server, "manual_write_allowed"), \
             patch.object(server.STORE, "get", return_value={"verifyWrites": True}), \
             patch.object(server, "uid", return_value="1234"), \
             patch.object(server, "write_user_area") as write_area, \
             patch.object(server, "read_battery", return_value={"uid": "1234", "battery": record}):
            result = server.write_battery(card, record)
            self.assertTrue(result["verified"])
            write_area.assert_called_once()
        changed = {**record, "sn": "WRONG"}
        with patch.object(server, "manual_write_allowed"), \
             patch.object(server.STORE, "get", return_value={"verifyWrites": True}), \
             patch.object(server, "uid", return_value="1234"), \
             patch.object(server, "write_user_area"), \
             patch.object(server, "read_battery", return_value={"uid": "1234", "battery": changed}):
            with self.assertRaisesRegex(RuntimeError, "read-back"):
                server.write_battery(card, record)

    def test_settings_persist_and_reject_invalid_values(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            store = SettingsStore(path)
            saved = store.save({"readerSelection": "ACS ACR122U", "verifyWrites": True, "logging": "debug"})
            self.assertEqual(SettingsStore(path).get(), saved)
            self.assertEqual(json.loads(path.read_text()), saved)
            with self.assertRaises(ValueError):
                store.save({"readerSelection": "auto", "verifyWrites": "false", "logging": "normal"})
            self.assertEqual(SettingsStore(path).get(), saved)


if __name__ == "__main__":
    unittest.main()
