import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "overlay/opt/battery-tag-interface/app"
sys.path.insert(0, str(APP))

from battery import upsert_robot_usage
from tracker import Tracker
from write_limit import WriteLimiter, WriteRateLimited
from write_queue import WriteQueue


class TrackingTests(unittest.TestCase):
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
            self.assertTrue(tracker.accept_driver({"protocol": 1, "runId": "robot-1", "seq": 1,
                                                   "voltageV": 11.8, "energyKj": 1.0}, True))
            self.assertTrue(tracker.accept_driver({"protocol": 1, "runId": "robot-1", "seq": 2,
                                                   "voltageV": 10.2, "energyKj": 4.0}, True))
            first = tracker.observe(card, False, True, True, "2612241231")
            self.assertEqual(first["id"], 1)
            self.assertEqual(first["energyKj"], 3.0)
            battery = upsert_robot_usage(battery, first["id"], first["when"],
                                         first["energyKj"], first["minimumVoltageV"])
            tracker.committed(first["id"])
            self.assertFalse(tracker.pending())
            self.assertIsNone(tracker.observe({"uid": card["uid"], "battery": battery},
                                              True, True, True, "2612241232"))
            tracker.accept_driver({"protocol": 1, "runId": "robot-1", "seq": 3,
                                   "voltageV": 9.9, "energyKj": 6.0}, True)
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
