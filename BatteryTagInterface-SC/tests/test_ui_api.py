import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

APP = Path(__file__).resolve().parents[1] / "overlay/opt/battery-tag-interface/app"
sys.path.insert(0, str(APP))

import server
from battery_cache import LastBatteryCache
from boot_tag import BootTagGuard
from pcsc import PcscError
from settings import SettingsStore
from write_queue import WriteQueue


class UiApiTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        cache = patch.object(server, "LAST_BATTERY",
                             LastBatteryCache(Path(temp.name) / "last-battery.json"))
        cache.start()
        self.addCleanup(cache.stop)

    def test_record_write_uses_free_slot_immediately(self):
        record = {"sn": "A0025", "fu": "2612241230", "cc": 0, "n": 0, "u": []}
        desired = {**record, "n": 1}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "WRITE_QUEUE", WriteQueue(Path(temp) / "queue.json")), \
             patch.object(server, "BOOT_TAG", BootTagGuard(Path(temp) / "boot-tag.json")), \
             patch.object(server, "QUEUE_RETRY_AFTER", 0.0), \
             patch.object(server, "manual_write_allowed"), \
             patch.object(server.STORE, "get", return_value={"readerSelection": "auto"}), \
             patch.object(server.systemcore_state, "enabled_status", return_value={"enabled": False}), \
             patch.object(server.WRITE_LIMITER, "remaining", return_value=0), \
             patch.object(server.WRITE_LIMITER, "reserve", return_value=1), \
             patch.object(server, "Pcsc") as pcsc, \
             patch.object(server, "read_battery", return_value={"uid": "ABCD", "battery": record}), \
             patch.object(server, "write_battery", return_value={"uid": "ABCD", "battery": desired, "verified": True}) as physical_write:
            pcsc.return_value.connect.return_value = MagicMock()
            result = server.queue_record(lambda current: {**current, "n": 1}, "Status")
            self.assertFalse(result["queued"])
            self.assertTrue(result["verified"])
            physical_write.assert_called_once()
            self.assertEqual(server.WRITE_QUEUE.count(), 0)

    def test_non_battery_record_is_rejected(self):
        for content in ("{}", "hello", '{"sn":"A0025"}'):
            with self.subTest(content=content), patch.object(server, "read_ndef", return_value={"text": content}):
                with self.assertRaises(server.BatteryTagFormatError):
                    server.read_battery(object())
        with patch.object(server, "read_ndef", side_effect=ValueError("No NDEF TLV found")):
            with self.assertRaises(server.BatteryTagFormatError):
                server.read_battery(object())

    def test_swapped_tag_is_rejected_before_queueing(self):
        record = {"sn": "B0025", "fu": "2612241230", "cc": 0, "n": 0, "u": []}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "BOOT_TAG", BootTagGuard(Path(temp) / "boot-tag.json")), \
             patch.object(server, "WRITE_QUEUE", WriteQueue(Path(temp) / "queue.json")), \
             patch.object(server, "manual_write_allowed"), \
             patch.object(server.STORE, "get", return_value={"readerSelection": "auto"}), \
             patch.object(server, "Pcsc") as pcsc, \
             patch.object(server, "read_battery", return_value={"uid": "BBBB", "battery": record}):
            server.BOOT_TAG.observe_valid("AAAA", "A0025")
            pcsc.return_value.connect.return_value = MagicMock()
            with self.assertRaises(server.TagSwappedError):
                server.queue_record(lambda current: {**current, "n": 1}, "Status")
            self.assertEqual(server.WRITE_QUEUE.count(), 0)

    def test_raw_write_checks_battery_format_before_reserving_slot(self):
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "BOOT_TAG", BootTagGuard(Path(temp) / "boot-tag.json")), \
             patch.object(server, "manual_write_allowed"), \
             patch.object(server.STORE, "get", return_value={"readerSelection": "auto"}), \
             patch.object(server.WRITE_LIMITER, "remaining", return_value=0), \
             patch.object(server.WRITE_LIMITER, "reserve") as reserve, \
             patch.object(server, "Pcsc") as pcsc, \
             patch.object(server, "read_battery", side_effect=server.BatteryTagFormatError("not a battery tag")):
            pcsc.return_value.connect.return_value = MagicMock()
            with self.assertRaises(server.BatteryTagFormatError):
                server.operation(lambda card: server.write_raw(card, b"test"), "Raw NDEF write")
            reserve.assert_not_called()

    def test_queue_worker_rechecks_identity_before_one_physical_write(self):
        record = {"sn": "A0025", "fu": "2612241230", "cc": 0, "n": 0, "u": []}
        desired = {**record, "n": 1}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "WRITE_QUEUE", WriteQueue(Path(temp) / "queue.json")), \
             patch.object(server, "BOOT_TAG", BootTagGuard(Path(temp) / "boot-tag.json")), \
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

    def test_queued_write_survives_tag_movement_and_waits_for_same_uid(self):
        record = {"sn": "A0025", "fu": "2612241230", "cc": 0, "n": 0, "u": []}
        desired = {**record, "n": 1}
        card = {"uid": "ABCD", "battery": record}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "WRITE_QUEUE", WriteQueue(Path(temp) / "queue.json")), \
             patch.object(server, "BOOT_TAG", BootTagGuard(Path(temp) / "boot-tag.json")), \
             patch.object(server, "QUEUE_RETRY_AFTER", 0.0), \
             patch.object(server.STORE, "get", return_value={"readerSelection": "auto"}), \
             patch.object(server.systemcore_state, "enabled_status", return_value={"enabled": False}), \
             patch.object(server.WRITE_LIMITER, "remaining", return_value=0), \
             patch.object(server.WRITE_LIMITER, "reserve", return_value=1), \
             patch.object(server, "Pcsc") as pcsc, \
             patch.object(server, "read_battery", return_value=card), \
             patch.object(server, "write_battery", return_value={"uid": "ABCD", "battery": desired,
                                                                 "verified": True}) as physical_write:
            server.WRITE_QUEUE.replace_manual("ABCD", "A0025", desired, "Status")
            self.assertIsNone(server.process_queued_write(None))
            self.assertIsNone(server.process_queued_write({"uid": "BBBB", "battery": record}))
            self.assertEqual(server.WRITE_QUEUE.count(), 1)
            physical_write.assert_not_called()

            pcsc.return_value.connect.side_effect = PcscError("Reader found, but no card is present")
            self.assertIsNone(server.process_queued_write(card))
            self.assertEqual(server.WRITE_QUEUE.count(), 1)
            physical_write.assert_not_called()

            server.QUEUE_RETRY_AFTER = 0.0
            pcsc.return_value.connect.side_effect = None
            pcsc.return_value.connect.return_value = MagicMock()
            self.assertIsNotNone(server.process_queued_write(card))
            physical_write.assert_called_once()
            self.assertEqual(server.WRITE_QUEUE.count(), 0)

    def test_overriding_to_new_tag_replaces_last_record_and_abandons_old_queue(self):
        old = {"sn": "A0025", "fu": "2612241230", "cc": 0, "n": 0, "u": []}
        new = {"sn": "B0026", "fu": "2612241231", "cc": 1, "n": 1, "u": []}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "WRITE_QUEUE", WriteQueue(Path(temp) / "queue.json")), \
             patch.object(server, "BOOT_TAG", BootTagGuard(Path(temp) / "boot-tag.json")), \
             patch.object(server.STORE, "get", return_value={"readerSelection": "auto"}), \
             patch.object(server.systemcore_state, "enabled_status", return_value={"enabled": False}), \
             patch.object(server, "Pcsc") as pcsc, \
             patch.object(server, "read_battery", return_value={"uid": "BBBB", "battery": new}):
            server.BOOT_TAG.observe_valid("AAAA", old["sn"])
            server.LAST_BATTERY.observe({"uid": "AAAA", "battery": old})
            server.WRITE_QUEUE.replace_manual("AAAA", old["sn"], {**old, "n": 1}, "Status")
            pcsc.return_value.connect.return_value = MagicMock()
            server.override_tag("BBBB")
            self.assertEqual(server.WRITE_QUEUE.count(), 0)
            self.assertEqual(server.LAST_BATTERY.snapshot(), {"uid": "BBBB", "battery": new})

    def test_queued_record_edits_coalesce_without_losing_usage(self):
        record = {"sn": "A0025", "fu": "2612241230", "cc": 0, "n": 0, "u": []}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "WRITE_QUEUE", WriteQueue(Path(temp) / "queue.json")), \
             patch.object(server, "BOOT_TAG", BootTagGuard(Path(temp) / "boot-tag.json")), \
             patch.object(server, "manual_write_allowed"), \
             patch.object(server.WRITE_LIMITER, "remaining", return_value=10), \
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
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "BOOT_TAG", BootTagGuard(Path(temp) / "boot-tag.json")), \
             patch.object(server, "manual_write_allowed"), \
             patch.object(server.STORE, "get", return_value={"verifyWrites": True}), \
             patch.object(server, "uid", return_value="1234"), \
             patch.object(server, "write_user_area") as write_area, \
             patch.object(server, "read_battery", return_value={"uid": "1234", "battery": record}):
            server.BOOT_TAG.observe_valid("1234", "A0025")
            result = server.write_battery(card, record)
            self.assertTrue(result["verified"])
            write_area.assert_called_once()
        changed = {**record, "sn": "WRONG"}
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(server, "BOOT_TAG", BootTagGuard(Path(temp) / "boot-tag.json")), \
             patch.object(server, "manual_write_allowed"), \
             patch.object(server.STORE, "get", return_value={"verifyWrites": True}), \
             patch.object(server, "uid", return_value="1234"), \
             patch.object(server, "write_user_area"), \
             patch.object(server, "read_battery", return_value={"uid": "1234", "battery": changed}):
            server.BOOT_TAG.observe_valid("1234", "A0025")
            with self.assertRaisesRegex(RuntimeError, "read-back"):
                server.write_battery(card, record)

    def test_settings_persist_and_reject_invalid_values(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "settings.json"
            store = SettingsStore(path)
            self.assertTrue(store.get()["writeOnBoot"])
            saved = store.save({"readerSelection": "ACS ACR122U", "verifyWrites": True, "logging": "debug"})
            self.assertEqual(SettingsStore(path).get(), saved)
            self.assertEqual(json.loads(path.read_text()), saved)
            with self.assertRaises(ValueError):
                store.save({"readerSelection": "auto", "verifyWrites": "false", "logging": "normal"})
            with self.assertRaises(ValueError):
                store.save({**saved, "writeOnBoot": "true"})
            with self.assertRaises(ValueError):
                store.save({**saved, "enforceDriverVersion": "false"})
            self.assertTrue(saved["enforceDriverVersion"])
            self.assertEqual(SettingsStore(path).get(), saved)


if __name__ == "__main__":
    unittest.main()
