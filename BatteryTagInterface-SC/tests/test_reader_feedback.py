import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

APP = Path(__file__).resolve().parents[1] / "overlay/opt/battery-tag-interface/app"
sys.path.insert(0, str(APP))

import reader_feedback
from reader_indicator import ReaderIndicator, choose_light
from pcsc import Card, PcscError


class ReaderFeedbackTests(unittest.TestCase):
    def test_patterns_match_acr122u_led_and_buzzer_protocol(self):
        self.assertEqual(reader_feedback.led_command("green", 1, 0, 1, 1),
                         bytes.fromhex("FF 00 40 0E 04 01 00 01 01"))
        self.assertEqual(reader_feedback.led_command("red", 5, 0, 1, 1),
                         bytes.fromhex("FF 00 40 0D 04 05 00 01 01"))
        self.assertEqual(reader_feedback.led_command("amber"),
                         bytes.fromhex("FF 00 40 0F 04 00 00 00 00"))

    def test_no_card_test_uses_direct_connection_and_never_writes_tag(self):
        reader = "ACS ACR122U PICC Interface 00 00"
        direct_card = Mock()
        pcsc = Mock()
        pcsc.readers.return_value = [reader]
        pcsc.connect.return_value = direct_card
        with patch.object(reader_feedback, "Pcsc", return_value=pcsc):
            self.assertEqual(reader_feedback.test_beep(), "escape")
        pcsc.connect.assert_called_once_with(reader, direct=True)
        direct_card.reader_command.assert_called_once_with(
            bytes.fromhex("FF 00 40 00 04 01 00 01 01"))
        direct_card.close.assert_called_once()

    def test_direct_failure_can_fall_back_to_present_card(self):
        reader = "ACS ACR122U PICC Interface 00 00"
        direct_card = Mock()
        direct_card.reader_command.side_effect = PcscError("escape unavailable")
        shared_card = Mock()
        pcsc = Mock()
        pcsc.readers.return_value = [reader]
        pcsc.connect.side_effect = [direct_card, shared_card]
        with patch.object(reader_feedback, "Pcsc", return_value=pcsc):
            self.assertEqual(reader_feedback.set_led("red"), "card")
        self.assertEqual([call.kwargs["direct"] for call in pcsc.connect.call_args_list],
                         [True, False])
        shared_card.reader_command.assert_called_once()
        direct_card.close.assert_called_once()
        shared_card.close.assert_called_once()

    def test_read_led_does_not_change_reader_state(self):
        reader = "ACS ACR122U PICC Interface 00 00"
        card = Mock()
        card.reader_command.return_value = b"\x90\x01"
        pcsc = Mock()
        pcsc.readers.return_value = [reader]
        pcsc.connect.return_value = card
        with patch.object(reader_feedback, "Pcsc", return_value=pcsc):
            self.assertEqual(reader_feedback.read_led(), "red")
        card.reader_command.assert_called_once_with(
            bytes.fromhex("FF 00 40 00 04 00 00 00 00"))
        card.close.assert_called_once()

    def test_led_response_accepts_current_state_in_second_status_byte(self):
        class Api:
            def SCardTransmit(self, handle, send_pci, send, send_length, recv_pci,
                              recv, recv_length):
                recv[0], recv[1] = 0x90, 0x02
                recv_length._obj.value = 2
                return 0

        card = Card(Api(), 1, 2, 2, "ACS ACR122U")
        self.assertEqual(card.reader_command(reader_feedback.led_command("green")),
                         b"\x90\x02")
        with self.assertRaisesRegex(PcscError, "SW=9002"):
            card.transmit(reader_feedback.led_command("green"))

    def test_attention_only_flashes_and_optional_driver_is_not_a_fault(self):
        base = dict(reader_ready=True, automatic=True, tag_uid="ABCD",
                    tag_error=None, tag_swapped=False, battery_status=0,
                    writing=False, write_failed=False, queued=False,
                    high_write_rate=False, recovery_conflict=False,
                    driver_mismatch=False, robot_state_unknown=False)
        self.assertEqual(choose_light(**base).public(),
                         {"color": "green", "mode": "solid", "reason": "Battery tag ready"})
        self.assertEqual(choose_light(**{**base, "writing": True}).public()["mode"], "solid")
        self.assertEqual(choose_light(**{**base, "tag_uid": None}).public()["color"], "amber")
        self.assertEqual(choose_light(**{**base, "tag_uid": None,
                                         "automatic": False}).public()["mode"], "solid")
        self.assertEqual(choose_light(**{**base, "tag_uid": None,
                                         "automatic": False}).public()["color"], "red")
        self.assertEqual(choose_light(**{**base, "queued": True}).public()["mode"], "flash")
        self.assertEqual(choose_light(**{**base, "tag_error": "invalid",
                                         "queued": True}).public()["color"], "red")
        self.assertEqual(choose_light(**{**base, "write_failed": True}).public()["color"], "red")
        self.assertEqual(choose_light(**{**base, "reader_ready": False}).public()["mode"], "off")

    def test_no_tag_flash_uses_native_red_without_repeated_refresh(self):
        base = dict(reader_ready=True, automatic=True, tag_uid="ABCD",
                    tag_error=None, tag_swapped=False, battery_status=0,
                    writing=False, write_failed=False, queued=False,
                    high_write_rate=False, recovery_conflict=False,
                    driver_mismatch=False, robot_state_unknown=False)
        reader = "ACS ACR122U PICC Interface 00 00"
        with patch("reader_indicator.monotonic", return_value=100.0) as clock, \
             patch("reader_indicator.reader_feedback.send") as send:
            indicator = ReaderIndicator()
            indicator.set_state(choose_light(**base), reader, tag_present=True)
            indicator.apply()
            self.assertFalse(indicator.due(100.1))
            self.assertFalse(indicator.due(100.21))
            indicator.set_state(choose_light(**{**base, "tag_uid": None,
                                                "automatic": False}), reader,
                                tag_present=False)
            indicator.apply()
            self.assertFalse(indicator.due(100.21))
            self.assertEqual(send.call_args.args[0], [reader_feedback.led_command("red")])
            indicator.set_state(choose_light(**{**base, "queued": True}), reader)
            indicator.apply()
            self.assertEqual(send.call_args.args[0], [reader_feedback.led_command("amber")])
            self.assertFalse(indicator.due(100.21))
            self.assertTrue(indicator.due(100.7))
            clock.return_value = 100.7
            indicator.apply()
            self.assertEqual(send.call_args.args[0], [reader_feedback.led_command("red")])
            indicator.preview("red", flash=True, seconds=2.0)
            indicator.apply()
            self.assertEqual(send.call_args.args[0], [reader_feedback.led_command("amber")])
            clock.return_value = 103.4
            indicator.apply()
            self.assertEqual(send.call_args.args[0], [reader_feedback.led_command("amber")])


if __name__ == "__main__":
    unittest.main()
