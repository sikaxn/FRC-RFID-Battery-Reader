import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "overlay/opt/battery-tag-interface/app"
sys.path.insert(0, str(APP))

from battery import upsert_robot_usage
from boot_tag import BootTagGuard, TagSwappedError
from tracker import DriverVersionMismatch, Tracker
from write_limit import WriteLimiter, WriteRateLimited
from write_queue import WriteQueue


class TrackingTests(unittest.TestCase):
    def test_manual_energy_counts_first_observed_total_after_disabled_baseline(self):
        with tempfile.TemporaryDirectory() as temp:
            tracker = Tracker(Path(temp) / "session.json")
            card = {"uid": "A1", "battery": {"sn": "A0025", "u": []}}
            sample = {"protocol": 1, "driverVersion": "1.12.0", "runId": "robot-1",
                      "energyStartsAtZero": True}
            tracker.accept_driver({**sample, "seq": 1, "energyKj": 2.0}, False, "1.12.0")
            tracker.accept_driver({**sample, "seq": 2, "energyKj": 5.0}, True, "1.12.0")
            tracker.observe(card, True, True, True, "2612241230")
            self.assertEqual(tracker.status(True)["sessionEnergyKj"], 3.0)
            tracker.accept_driver({**sample, "seq": 3, "energyKj": 7.0}, True, "1.12.0")
            self.assertEqual(tracker.status(True)["sessionEnergyKj"], 5.0)

            second = Tracker(Path(temp) / "second.json")
            second.observe(card, True, True, True, "2612241230")
            second.accept_driver({**sample, "seq": 1, "energyKj": 4.0}, True, "1.12.0")
            self.assertEqual(second.status(True)["sessionEnergyKj"], 4.0)

    def test_driver_version_mismatch_is_reported_until_matching_sample(self):
        with tempfile.TemporaryDirectory() as temp:
            tracker = Tracker(Path(temp) / "session.json")
            sample = {"protocol": 1, "driverVersion": "1.6.0",
                      "runId": "robot-1", "seq": 1, "voltageV": 12.0}
            with self.assertRaises(DriverVersionMismatch):
                tracker.accept_driver(sample, False, "1.7.0")
            self.assertTrue(tracker.status(True)["driverVersionMismatch"])
            self.assertEqual(tracker.status(True)["driverReportedVersion"], "1.6.0")
            sample["driverVersion"] = "1.7.0"
            tracker.accept_driver(sample, False, "1.7.0")
            self.assertFalse(tracker.status(True)["driverVersionMismatch"])

    def test_custom_driver_can_skip_version_enforcement(self):
        with tempfile.TemporaryDirectory() as temp:
            tracker = Tracker(Path(temp) / "session.json")
            self.assertTrue(tracker.accept_driver({"protocol": 1, "runId": "my-driver",
                                                   "seq": 1, "voltageV": 12.4}, False, None))
            self.assertFalse(tracker.status(True)["driverVersionMismatch"])
            self.assertIsNone(tracker.status(True)["driverReportedVersion"])

    def test_tag_swap_requires_override_and_boot_resets_lock(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            boot = folder / "boot"
            boot.write_text("first-boot")
            path = folder / "boot-tag.json"
            guard = BootTagGuard(path, boot)
            guard.observe_valid("AAAA", "BAT-1")
            guard.require("AAAA")
            restarted = BootTagGuard(path, boot)
            restarted.observe_valid("BBBB", "BAT-2")
            with self.assertRaises(TagSwappedError):
                restarted.require("BBBB")
            self.assertTrue(restarted.status()["tagSwapped"])
            self.assertTrue(restarted.override("BBBB", "BAT-2"))
            restarted.require("BBBB")
            boot.write_text("second-boot")
            next_boot = BootTagGuard(path, boot)
            self.assertIsNone(next_boot.status()["expectedTagUid"])

    def test_optional_boot_write_creates_one_placeholder_then_updates_it(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            boot = folder / "boot"
            boot.write_text("first-boot")
            path = folder / "session.json"
            tracker = Tracker(path, boot_id_path=boot)
            record = {"sn": "5516-025", "fu": "2612241200", "cc": 0, "n": 0, "u": []}
            card = {"uid": "A1", "battery": record}
            self.assertIsNone(tracker.observe(card, False, True, True, "2612241200"))
            initial = tracker.observe(card, False, True, True, "2612241200", True)
            self.assertEqual((initial["phase"], initial["id"], initial["when"]),
                             ("initial", 1, "0000000000"))
            record = upsert_robot_usage(record, initial["id"], initial["when"], 0, None)
            tracker.committed(initial["id"], phase="initial")
            self.assertFalse(tracker.pending())
            card["battery"] = record
            restarted = Tracker(path, boot_id_path=boot)
            self.assertIsNone(restarted.observe(card, False, True, True, "2612241201", True))
            self.assertIsNone(restarted.observe(card, True, True, True, "2612241202", True))
            final = restarted.observe(card, False, True, True, "2612241203", True)
            self.assertEqual((final["phase"], final["id"], final["when"]),
                             ("final", 1, "2612241202"))
            record = upsert_robot_usage(record, final["id"], final["when"], 3, 11.5)
            self.assertEqual(len(record["u"]), 1)
            self.assertEqual(record["u"][0]["e"], 3)
            restarted.committed(final["id"], phase="final")
            boot.write_text("second-boot")
            next_boot = Tracker(path, boot_id_path=boot)
            card["battery"] = record
            self.assertEqual(next_boot.observe(card, False, True, True,
                                               "2612241300", True)["id"], 2)

    def test_power_cut_before_initial_write_recovers_both_boot_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            boot = folder / "boot"
            path = folder / "session.json"
            boot.write_text("boot-one")
            record = {"sn": "5516-025", "fu": "2612241200", "cc": 0, "n": 0, "u": []}
            card = {"uid": "A1", "battery": record}
            first = Tracker(path, boot).observe(card, False, True, True, "2612241200", True)
            self.assertEqual(first["id"], 1)
            # No NFC write completed before power was cut.
            boot.write_text("boot-two")
            recovered = Tracker(path, boot)
            previous = recovered.observe(card, False, True, True, "2612241201", True)
            self.assertEqual((previous["phase"], previous["id"]), ("initial", 1))
            record = upsert_robot_usage(record, previous["id"], previous["when"], 0, None)
            card["battery"] = record
            recovered.committed(1, phase="initial")
            current = recovered.observe(card, False, True, True, "2612241202", True)
            self.assertEqual((current["phase"], current["id"]), ("initial", 2))
            record = upsert_robot_usage(record, current["id"], current["when"], 0, None)
            card["battery"] = record
            recovered.committed(2, phase="initial")
            self.assertEqual(len(record["u"]), 2)
            self.assertIsNone(Tracker(path, boot).observe(card, False, True, True,
                                                           "2612241203", True))

    def test_power_cut_during_usage_finishes_old_boot_before_new_one(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            boot = folder / "boot"
            path = folder / "session.json"
            boot.write_text("boot-one")
            record = {"sn": "5516-025", "fu": "2612241200", "cc": 0, "n": 0, "u": []}
            card = {"uid": "A1", "battery": record}
            old = Tracker(path, boot)
            initial = old.observe(card, False, True, True, "2612241200", True)
            record = upsert_robot_usage(record, initial["id"], initial["when"], 0, None)
            card["battery"] = record
            old.committed(1, phase="initial")
            old.observe(card, True, True, True, "2612241201", True)
            old.accept_driver({"protocol": 1, "driverVersion": "1.9.0",
                               "runId": "old", "seq": 1, "energyKj": 2.0}, True, "1.9.0")
            old.accept_driver({"protocol": 1, "driverVersion": "1.9.0",
                               "runId": "old", "seq": 2, "energyKj": 4.0}, True, "1.9.0")
            old._save(force=True)  # Simulate the periodic session snapshot reaching storage.
            boot.write_text("boot-two")
            recovered = Tracker(path, boot)
            recovered.accept_driver({"protocol": 1, "driverVersion": "1.9.0",
                                     "runId": "new", "seq": 1, "energyKj": 10.0},
                                    True, "1.9.0")
            self.assertIsNone(recovered.observe(card, True, True, False,
                                                "2612241300", True))
            previous = recovered.observe(card, False, True, False,
                                         "2612241301", True)
            self.assertEqual((previous["phase"], previous["id"], previous["energyKj"]),
                             ("final", 1, 2.0))
            record = upsert_robot_usage(record, 1, previous["when"],
                                        previous["energyKj"], None)
            card["battery"] = record
            recovered.committed(1, phase="final")
            current = recovered.observe(card, False, True, False,
                                        "2612241302", True)
            self.assertEqual((current["phase"], current["id"]), ("initial", 2))

    def test_recovery_skips_old_entry_when_tag_was_used_elsewhere(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            boot = folder / "boot"
            path = folder / "session.json"
            boot.write_text("boot-one")
            record = {"sn": "5516-025", "fu": "2612241200", "cc": 0, "n": 0, "u": []}
            card = {"uid": "A1", "battery": record}
            old = Tracker(path, boot)
            initial = old.observe(card, False, True, True, "2612241200", True)
            record = upsert_robot_usage(record, initial["id"], initial["when"], 0, None)
            old.committed(1, phase="initial")
            old.observe({"uid": "A1", "battery": record}, True, True, True,
                        "2612241201", True)
            # Another tracker added an entry while this SystemCore was off.
            record = upsert_robot_usage(record, 2, "2612241259", 5, 12.0)
            boot.write_text("boot-two")
            recovered = Tracker(path, boot)
            current = recovered.observe({"uid": "A1", "battery": record},
                                        False, True, True, "2612241300", True)
            self.assertEqual((current["phase"], current["id"]), ("initial", 3))
            self.assertIn("used elsewhere", recovered.status(True)["recoveryConflict"])
            self.assertIn("latest usage ID 2", recovered.take_recovery_conflict())
            self.assertIsNone(recovered.take_recovery_conflict())
            self.assertFalse(recovered.owns_intent({"uid": "A1", "id": 1,
                                                    "bootId": "boot-one"}))
            self.assertTrue(recovered.owns_intent(current))

    def test_recovery_rechecks_latest_id_before_writing(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            boot = folder / "boot"
            path = folder / "session.json"
            boot.write_text("boot-one")
            record = {"sn": "5516-025", "fu": "2612241200", "cc": 0, "n": 0, "u": []}
            card = {"uid": "A1", "battery": record}
            old = Tracker(path, boot)
            initial = old.observe(card, False, True, True, "2612241200", True)
            record = upsert_robot_usage(record, initial["id"], initial["when"], 0, None)
            old.committed(1, phase="initial")
            old.observe({"uid": "A1", "battery": record}, True, True, True,
                        "2612241201", True)
            boot.write_text("boot-two")
            recovered = Tracker(path, boot)
            intent = recovered.observe({"uid": "A1", "battery": record},
                                       False, True, True, "2612241300", True)
            self.assertTrue(intent["recovery"])
            changed = upsert_robot_usage(record, 2, "2612241259", 5, 12.0)
            self.assertFalse(recovered.validate_recovery(intent, changed))
            self.assertIn("latest usage ID 2", recovered.status(True)["recoveryConflict"])
            self.assertFalse(recovered.owns_intent(intent))

    def test_queue_keeps_latest_record_per_tag_and_merges_auto_intent(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "queue.json"
            queue = WriteQueue(path)
            queue.replace_manual("A1", "OLD", {"sn": "NEW", "n": 1}, "Status")
            intent = {"uid": "A1", "serial": "OLD", "id": 4, "when": "2612241230",
                      "energyKj": 3.0, "minimumVoltageV": 11.2}
            self.assertFalse(queue.submit_auto(intent))
            queue.replace_manual("A1", "OLD", {"sn": "NEW", "n": 2}, "Status")
            queue.replace_manual("B2", "OTHER", {"sn": "OTHER", "n": 0}, "Status")
            saved = WriteQueue(path)
            self.assertEqual(saved.count(), 2)
            self.assertEqual(saved.get("A1")["record"]["n"], 2)
            self.assertEqual(saved.get("A1")["autoIntent"], intent)
            self.assertEqual(saved.get("A1")["expectedSerial"], "OLD")
            self.assertTrue(saved.remove("A1"))
            self.assertEqual(WriteQueue(path).count(), 1)

    def test_six_writes_in_rolling_minute_raise_warning_count(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "boot").write_text("boot-one")
            with patch("write_limit.monotonic", return_value=100.0), patch("write_limit.time", return_value=1000.0):
                limiter = WriteLimiter(folder / "limit.json", boot_id_path=folder / "boot")
            for index in range(6):
                with patch("write_limit.monotonic", return_value=100.0 + index * 10), \
                     patch("write_limit.time", return_value=1000.0 + index * 10):
                    self.assertEqual(limiter.reserve(), index + 1)
            with patch("write_limit.monotonic", return_value=150.0):
                self.assertEqual(WriteLimiter(folder / "limit.json", boot_id_path=folder / "boot").count_last_minute(), 6)
            with patch("write_limit.monotonic", return_value=160.0):
                self.assertEqual(limiter.count_last_minute(), 5)

    def test_one_usage_entry_survives_multiple_enable_cycles(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "session.json"
            tracker = Tracker(path)
            battery = {"sn": "5516-025", "fu": "2612241200", "cc": 0, "n": 0, "u": []}
            card = {"uid": "A1B2C3D4", "battery": battery}
            self.assertIsNone(tracker.observe(card, True, True, True, "2612241230"))
            self.assertTrue(tracker.accept_driver({"protocol": 1, "driverVersion": "1.7.0",
                                                   "runId": "robot-1", "seq": 1,
                                                   "voltageV": 11.8, "energyKj": 1.0}, True, "1.7.0"))
            self.assertTrue(tracker.accept_driver({"protocol": 1, "driverVersion": "1.7.0",
                                                   "runId": "robot-1", "seq": 2,
                                                   "voltageV": 10.2, "energyKj": 4.0}, True, "1.7.0"))
            first = tracker.observe(card, False, True, True, "2612241231")
            self.assertEqual(first["id"], 1)
            self.assertEqual(first["energyKj"], 3.0)
            battery = upsert_robot_usage(battery, first["id"], first["when"],
                                         first["energyKj"], first["minimumVoltageV"])
            tracker.committed(first["id"])
            self.assertFalse(tracker.pending())
            self.assertIsNone(tracker.observe({"uid": card["uid"], "battery": battery},
                                              True, True, True, "2612241232"))
            tracker.accept_driver({"protocol": 1, "driverVersion": "1.7.0",
                                   "runId": "robot-1", "seq": 3,
                                   "voltageV": 9.9, "energyKj": 6.0}, True, "1.7.0")
            second = tracker.observe({"uid": card["uid"], "battery": battery},
                                     False, True, True, "2612241233")
            self.assertEqual(second["id"], 1)
            battery = upsert_robot_usage(battery, second["id"], second["when"],
                                         second["energyKj"], second["minimumVoltageV"])
            self.assertEqual(len(battery["u"]), 1)
            self.assertEqual(battery["u"][0]["e"], 5)
            self.assertEqual(battery["u"][0]["v"], 9.9)
            tracker.committed(second["id"])
            self.assertFalse(Tracker(path).pending())

    def test_pending_write_requires_same_uid_and_disable_strategy(self):
        with tempfile.TemporaryDirectory() as temp:
            tracker = Tracker(Path(temp) / "session.json")
            card = {"uid": "A1", "battery": {"sn": "A0025", "u": []}}
            tracker.observe(card, True, True, True, "2612241230")
            self.assertIsNone(tracker.observe({**card, "uid": "B2"}, False, True, True, "2612241231"))
            self.assertIsNone(tracker.observe(card, False, True, False, "2612241231"))
            self.assertIsNotNone(tracker.observe(card, False, True, True, "2612241231"))

    def test_write_limit_covers_restarts_and_manual_auto_shared_path(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "boot").write_text("boot-one")
            with patch("write_limit.monotonic", return_value=100.0), patch("write_limit.time", return_value=1000.0):
                manual = WriteLimiter(folder / "limit.json", boot_id_path=folder / "boot")
                manual.reserve()
            with patch("write_limit.monotonic", return_value=109.9), patch("write_limit.time", return_value=1009.9):
                automatic = WriteLimiter(folder / "limit.json", boot_id_path=folder / "boot")
                with self.assertRaises(WriteRateLimited):
                    automatic.reserve()
            with patch("write_limit.monotonic", return_value=110.0), patch("write_limit.time", return_value=1010.0):
                automatic.reserve()
            (folder / "boot").write_text("boot-two")
            with patch("write_limit.monotonic", return_value=2.0), patch("write_limit.time", return_value=2000.0):
                rebooted = WriteLimiter(folder / "limit.json", boot_id_path=folder / "boot")
                with self.assertRaises(WriteRateLimited):
                    rebooted.reserve()


if __name__ == "__main__":
    unittest.main()
