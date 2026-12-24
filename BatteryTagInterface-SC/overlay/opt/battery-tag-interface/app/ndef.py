"""ACR122U / MIFARE Classic NDEF operations shared by the web API."""
from __future__ import annotations

from pcsc import Card

NDEF_KEY = bytes.fromhex("D3F7D3F7D3F7")
DEFAULT_KEY = bytes.fromhex("FFFFFFFFFFFF")
USER_BLOCKS = [block for block in range(4, 64) if block % 4 != 3]
CAPACITY = len(USER_BLOCKS) * 16

def _apdu(card: Card, data: bytes) -> bytes:
    return card.transmit(data)

def _load_keys(card: Card):
    _apdu(card, bytes([0xFF, 0x82, 0, 0, 6]) + NDEF_KEY)
    _apdu(card, bytes([0xFF, 0x82, 0, 1, 6]) + DEFAULT_KEY)

def _auth(card: Card, block: int):
    last = None
    for key_type, slot in ((0x60, 0), (0x60, 1), (0x61, 0), (0x61, 1)):
        try:
            _apdu(card, bytes([0xFF, 0x86, 0, 0, 5, 1, 0, block, key_type, slot]))
            return
        except Exception as exc:
            last = exc
    raise RuntimeError(f"Cannot authenticate block {block}: {last}")

def uid(card: Card) -> str:
    return _apdu(card, bytes.fromhex("FFCA000000")).hex().upper()

def read_user_area(card: Card) -> bytes:
    _load_keys(card)
    result = bytearray()
    for block in USER_BLOCKS:
        _auth(card, block)
        result.extend(_apdu(card, bytes([0xFF, 0xB0, 0, block, 0x10])))
    return bytes(result)

def write_user_area(card: Card, data: bytes):
    if len(data) > CAPACITY:
        raise ValueError(f"NDEF is {len(data)} bytes; maximum is {CAPACITY}")
    _load_keys(card)
    padded = data.ljust(CAPACITY, b"\0")
    for index, block in enumerate(USER_BLOCKS):
        _auth(card, block)
        _apdu(card, bytes([0xFF, 0xD6, 0, block, 0x10]) + padded[index * 16:(index + 1) * 16])

def _write_block(card: Card, block: int, data: bytes):
    if len(data) != 16: raise ValueError("A MIFARE block must be 16 bytes")
    _auth(card, block)
    _apdu(card, bytes([0xFF, 0xD6, 0, block, 0x10]) + data)

def initialize_classic_1k(card: Card):
    """Make a factory-key or existing NDEF-key MIFARE Classic 1K tag writable.

    This deliberately never changes block 0 (the manufacturer UID block).
    It resets data blocks, writes the NDEF MAD marker, and applies the NFC
    Forum NDEF Key A to sectors 0–15, matching the original Python tool.
    """
    _load_keys(card)
    zero = b"\0" * 16
    for sector in range(16):
        first, trailer = sector * 4, sector * 4 + 3
        for block in range(first + 1 if sector == 0 else first, trailer):
            _write_block(card, block, zero)
        _write_block(card, trailer, NDEF_KEY + bytes.fromhex("FF078069") + DEFAULT_KEY)
    # MIFARE Application Directory: sector 1 is NFC Forum NDEF (0x03E1).
    _write_block(card, 1, NDEF_KEY + bytes.fromhex("03E1") + b"\0" * 8)
    _write_block(card, 2, zero)

def _tlv(message: bytes) -> bytes:
    if len(message) < 0xFF:
        return b"\x03" + bytes([len(message)]) + message + b"\xFE"
    return b"\x03\xFF" + len(message).to_bytes(2, "big") + message + b"\xFE"

def wrap_raw_ndef(message: bytes) -> bytes:
    return _tlv(message)

def unwrap_ndef_tlv(data: bytes) -> bytes:
    i = 0
    while i < len(data):
        tag = data[i]
        if tag == 0x00:
            i += 1; continue
        if tag == 0xFE: break
        if i + 1 >= len(data): break
        if data[i + 1] == 0xFF:
            if i + 3 >= len(data): break
            length, start = int.from_bytes(data[i + 2:i + 4], "big"), i + 4
        else:
            length, start = data[i + 1], i + 2
        if tag == 0x03:
            if start + length > len(data): raise ValueError("Truncated NDEF TLV")
            return data[start:start + length]
        i = start + length
    raise ValueError("No NDEF TLV found on card")

def text_record(text: str) -> bytes:
    payload = b"\x02en" + text.encode("utf-8")
    header = b"\xD1\x01"
    return header + bytes([len(payload)]) + b"T" + payload if len(payload) < 256 else b"\xC1\x01" + len(payload).to_bytes(4, "big") + b"T" + payload

def parse_text_record(message: bytes) -> str | None:
    if len(message) < 4 or (message[0] & 7) != 1: return None
    type_len, short = message[1], bool(message[0] & 0x10)
    pos = 2
    length = message[pos] if short else int.from_bytes(message[pos:pos + 4], "big")
    pos += 1 if short else 4
    kind = message[pos:pos + type_len]; pos += type_len
    payload = message[pos:pos + length]
    if kind != b"T" or not payload: return None
    return payload[1 + (payload[0] & 0x3F):].decode("utf-8", "replace")
