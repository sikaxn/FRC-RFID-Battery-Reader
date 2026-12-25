import sys
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "overlay/opt/battery-tag-interface/app"
sys.path.insert(0, str(APP))

from battery_cache import LastBatteryCache


class LastBatteryCacheTests(unittest.TestCase):
    def test_removed_tag_retains_data_and_new_tag_replaces_it(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "last.json"
            cache = LastBatteryCache(path)
            old = {"uid": "AAAA", "battery": {"sn": "A0025", "fu": "2612241230",
                                                 "cc": 0, "n": 0, "u": []}}
            new = {"uid": "BBBB", "battery": {"sn": "B0026", "fu": "2612241230",
                                                 "cc": 0, "n": 0, "u": []}}
            self.assertEqual(cache.nt_state(None, None)["battery"], None)

            cache.observe(old)
            old["battery"]["sn"] = "CHANGED"
            removed = cache.nt_state(None, None)
            self.assertEqual(removed, {"tagPresent": False, "lastKnown": True,
                                       "readerUid": None, "uid": "AAAA",
                                       "battery": {"sn": "A0025", "fu": "2612241230",
                                                   "cc": 0, "n": 0, "u": []}})
            self.assertEqual(LastBatteryCache(path).snapshot()["battery"]["sn"], "A0025")

            # A different UID can be visible before its record is validated.
            self.assertEqual(cache.nt_state(None, "BBBB")["uid"], "AAAA")
            cache.observe(new)
            self.assertEqual(cache.nt_state(new, "BBBB")["tagPresent"], True)
            self.assertEqual(cache.nt_state(None, None)["battery"]["sn"], "B0026")
            cache.forget_uid("AAAA")
            self.assertEqual(cache.snapshot()["uid"], "BBBB")
            cache.forget_uid("BBBB")
            self.assertIsNone(LastBatteryCache(path).snapshot()["battery"])


if __name__ == "__main__":
    unittest.main()
