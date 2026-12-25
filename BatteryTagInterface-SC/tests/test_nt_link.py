import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

APP = Path(__file__).resolve().parents[1] / "overlay/opt/battery-tag-interface/app"
sys.path.insert(0, str(APP))

from nt_link import NtLink


class FakeTopic:
    def __init__(self):
        self.value = None
        self.default = None

    def publish(self):
        return self

    def subscribe(self, default):
        self.default = default
        return self

    def set(self, value):
        self.value = value

    def get(self):
        return self.default if self.value is None else self.value

    def close(self):
        pass


class FakeInstance:
    def __init__(self):
        self.topics = {}

    @staticmethod
    def create():
        return FakeInstance()

    @staticmethod
    def destroy(instance):
        pass

    def set_server(self, host, port):
        self.server = (host, port)

    def start_client(self, name):
        pass

    def stop_client(self):
        pass

    def is_connected(self):
        return True

    def _topic(self, name):
        return self.topics.setdefault(name, FakeTopic())

    get_string_topic = _topic
    get_integer_topic = _topic
    get_double_topic = _topic
    get_boolean_topic = _topic


class NtLinkTests(unittest.TestCase):
    def test_typed_state_and_driver_with_json_fallback(self):
        with patch.dict(sys.modules, {"ntcore": SimpleNamespace(NetworkTableInstance=FakeInstance)}):
            link = NtLink()
            self.assertEqual(link.instance.server, ("127.0.0.1", 6810))
            link.publish_state({"protocol": 1, "version": "1.8.0", "tagPresent": True,
                                "uid": "A1B2", "battery": {"sn": "5516-003", "fu": "2612241230",
                                                           "cc": 4, "n": 0, "u": []},
                                "service": {"pendingWrite": False, "sessionId": 7,
                                            "sessionEnergyKj": None}})
            topics = link.instance.topics
            self.assertEqual(topics["/BatteryTracker/Tag/SerialNumber"].get(), "5516-003")
            self.assertEqual(topics["/BatteryTracker/Session/Id"].get(), 7)
            self.assertEqual(topics["/BatteryTracker/Session/EnergyKj"].get(), -1)
            self.assertEqual(json.loads(topics["/BatteryTracker/State"].get())["uid"], "A1B2")
            link.publish_state({"protocol": 1, "version": "1.8.0",
                                "tagPresent": False, "lastKnown": True,
                                "readerUid": None, "uid": "A1B2",
                                "battery": {"sn": "5516-003", "fu": "2612241230",
                                            "cc": 4, "n": 0, "u": []},
                                "service": {}})
            self.assertFalse(topics["/BatteryTracker/Tag/Present"].get())
            self.assertTrue(topics["/BatteryTracker/Tag/LastKnown"].get())
            self.assertEqual(topics["/BatteryTracker/Tag/SerialNumber"].get(), "5516-003")
            self.assertEqual(topics["/BatteryTracker/Tag/ReaderUID"].get(), "")

            for name, value in (("Version", "1.8.0"), ("RunId", "robot-1"),
                                ("VoltageV", 12.6), ("PowerW", -1),
                                ("EnergyKj", 2.5), ("EnergyStartsAtZero", True),
                                ("Sequence", 1)):
                topics[f"/BatteryTracker/Driver/{name}"].set(value)
            self.assertEqual(link.read_driver(), {"protocol": 1, "driverVersion": "1.8.0",
                                                  "runId": "robot-1", "seq": 1,
                                                  "voltageV": 12.6, "energyKj": 2.5,
                                                  "energyStartsAtZero": True})
            self.assertIsNone(link.read_driver())
            topics["/BatteryTracker/Driver"].set('{"protocol":1,"driverVersion":"custom","runId":"custom-1","seq":1}')
            self.assertEqual(link.read_driver()["runId"], "custom-1")
            link.close()


if __name__ == "__main__":
    unittest.main()
