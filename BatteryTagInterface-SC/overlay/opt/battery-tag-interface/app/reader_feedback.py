"""ACR122U LED and buzzer feedback. Caller serializes access with NFC_LOCK."""
from __future__ import annotations

from pcsc import Pcsc, PcscError


COLORS = {"off": 0x0C, "red": 0x0D, "green": 0x0E, "amber": 0x0F}
PATTERNS = {
    "identified": ("green", 1, 0, 1),
    "written": ("green", 1, 1, 2),
    "invalid": ("red", 5, 0, 1),
    "error": ("red", 5, 0, 1),
}


def is_supported(reader: str) -> bool:
    return "ACR122U" in reader.upper()


def led_command(color: str, t1: int = 0, t2: int = 0, repeats: int = 0,
                buzzer: int = 0) -> bytes:
    if color not in COLORS:
        raise ValueError("LED color must be off, red, green, or amber")
    if not all(0 <= value <= 255 for value in (t1, t2, repeats, buzzer)):
        raise ValueError("Invalid reader feedback timing")
    return bytes((0xFF, 0, 0x40, COLORS[color], 4, t1, t2, repeats, buzzer))


def send(commands: list[bytes], reader: str | None = None, card=None) -> str:
    """Try no-card escape first; use a card connection if escape is unavailable."""
    if card is not None:
        if not is_supported(card.reader):
            raise PcscError("Reader LED and buzzer control requires an ACR122U")
        for command in commands:
            card.reader_command(command)
        return "card"

    pcsc = Pcsc()
    available = pcsc.readers()
    if not available:
        raise PcscError("No PC/SC readers found")
    selected = reader or next((name for name in available if is_supported(name)), available[0])
    if not is_supported(selected):
        raise PcscError("Reader LED and buzzer control requires an ACR122U")
    escape_error = None
    for direct in (True, False):
        connection = None
        try:
            connection = pcsc.connect(selected, direct=direct)
            for command in commands:
                connection.reader_command(command)
            return "escape" if direct else "card"
        except PcscError as exc:
            if not direct:
                raise PcscError(f"Reader control unavailable: {exc}; escape: {escape_error}") from exc
            escape_error = exc
        finally:
            if connection is not None:
                connection.close()
    raise PcscError(f"Reader control unavailable: {escape_error}")


def configure(reader: str, card=None) -> str:
    # Reader default is to beep on any detected PICC, even an invalid tag.
    return send([bytes.fromhex("FF 00 52 00 00")], reader, card)


def signal(kind: str, reader: str | None = None, card=None) -> str:
    color, t1, t2, repeats = PATTERNS[kind]
    return send([led_command(color, t1, t2, repeats, 1)], reader, card)


def set_led(color: str, reader: str | None = None, card=None) -> str:
    return send([led_command(color)], reader, card)


def test_beep(reader: str | None = None, card=None) -> str:
    # P2=0 leaves both LEDs unchanged.
    return send([bytes.fromhex("FF 00 40 00 04 01 00 01 01")], reader, card)


def read_led(reader: str | None = None) -> str:
    """Read the ACR122U's reported LED state without changing it."""
    pcsc = Pcsc()
    available = pcsc.readers()
    selected = reader or next((name for name in available if is_supported(name)), None)
    if selected is None or not is_supported(selected):
        raise PcscError("No ACR122U reader found")
    card = pcsc.connect(selected, direct=True)
    try:
        raw = card.reader_command(bytes.fromhex("FF 00 40 00 04 00 00 00 00"))
        return ("off", "red", "green", "amber")[raw[1] & 0x03]
    finally:
        card.close()
