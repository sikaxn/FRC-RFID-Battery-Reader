import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

APP = Path(__file__).resolve().parents[1] / "overlay/opt/battery-tag-interface/app"
sys.path.insert(0, str(APP))

import server
from settings import SettingsStore
from write_queue import WriteQueue


class UiApiTests(unittest.TestCase):
    def test_queue_worker_rechecks_identity_before_one_physical_write(self):
        record = {"sn": "A0025", "fu": "2612241230", "cc": 0, "n": 0, "u": []}
        desired = {**record, "n": 1}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "WRITE_QUEUE", WriteQueue(Path(temp) / "queue.json")), \
             patch.object(server.STORE, "get", return_value={"readerSelection": "auto"}), \
             patch.object(server.systemcore_state, "enabled_status", return_value={"enabled": False}), \
             patch.object(server.WRITE_LIMITER, "remaining", return_value=0), \
             patch.object(server.WRITE_LIMITER, "reserve", return_value=1), \
             patch.object(server, "Pcsc") as pcsc, \
             patch.object(server, "read_battery", return_value={"uid": "ABCD", "battery": record}), \
             patch.object(server, "write_battery") as physical_write:
            pcsc.return_value.connect.return_value = MagicMock()
            server.WRITE_QUEUE.replace_manual("ABCD", "A0025", desired, "Status")
            server.process_queued_write({"uid": "ABCD", "battery": record})
            physical_write.assert_called_once()
            self.assertEqual(physical_write.call_args.args[1], desired)
            self.assertEqual(server.WRITE_QUEUE.count(), 0)

    def test_queued_record_edits_coalesce_without_losing_usage(self):
        record = {"sn": "A0025", "fu": "2612241230", "cc": 0, "n": 0, "u": []}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "WRITE_QUEUE", WriteQueue(Path(temp) / "queue.json")), \
             patch.object(server, "manual_write_allowed"), \
             patch.object(server.STORE, "get", return_value={"readerSelection": "auto"}), \
             patch.object(server, "Pcsc") as pcsc, \
             patch.object(server, "read_battery", return_value={"uid": "ABCD", "battery": record}):
            pcsc.return_value.connect.return_value = MagicMock()
            first = server.queue_record(lambda current: {**current, "n": 1}, "Status")
            second = server.queue_record(
                lambda current: server.add_usage(current, 2, 5, 12.0, "2612241231"),
                "Usage")
            self.assertTrue(first["queued"] and second["queued"])
            self.assertEqual(server.WRITE_QUEUE.count(), 1)
            self.assertEqual(second["battery"]["n"], 1)
            self.assertEqual(second["battery"]["cc"], 1)
            self.assertEqual(second["battery"]["u"][0]["e"], 5)
            self.assertEqual(WriteQueue(Path(temp) / "queue.json").get("ABCD")["record"],
                             second["battery"])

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
