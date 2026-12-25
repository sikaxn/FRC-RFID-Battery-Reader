"""Small PC/SC wrapper for Systemcore.  No Python smart-card package required."""
from __future__ import annotations

import ctypes as C
from ctypes import byref
from pathlib import Path

SCARD_SCOPE_SYSTEM = 2
SCARD_SHARE_SHARED = 2
SCARD_SHARE_DIRECT = 3
SCARD_PROTOCOL_T0 = 1
SCARD_PROTOCOL_T1 = 2
SCARD_LEAVE_CARD = 0
SCARD_S_SUCCESS = 0
SCARD_E_NO_SMARTCARD = 0x8010000C
SCARD_E_UNKNOWN_READER = 0x80100009
SCARD_E_NO_READERS_AVAILABLE = 0x8010002E
IOCTL_CCID_ESCAPE = 0x42000000 + 1  # pcsc-lite CCID: SCARD_CTL_CODE(1)

DWORD = C.c_uint32
LONG = C.c_int32
SCARDCONTEXT = C.c_size_t
SCARDHANDLE = C.c_size_t

class SCARD_IO_REQUEST(C.Structure):
    _fields_ = [("dwProtocol", DWORD), ("cbPciLength", DWORD)]

class PcscError(RuntimeError):
    pass

def _hex_error(code: int) -> str:
    return f"0x{C.c_uint32(code).value:08X}"

class Card:
    def __init__(self, api, context, handle, protocol, reader):
        self.api, self.context, self.handle, self.protocol, self.reader = api, context, handle, protocol, reader

    def close(self):
        if self.handle:
            self.api.SCardDisconnect(self.handle, SCARD_LEAVE_CARD)
            self.handle = 0
        if self.context:
            self.api.SCardReleaseContext(self.context)
            self.context = 0

    def exchange(self, apdu: bytes) -> bytes:
        send_pci = SCARD_IO_REQUEST(self.protocol, C.sizeof(SCARD_IO_REQUEST))
        send = (C.c_ubyte * len(apdu)).from_buffer_copy(apdu)
        recv = (C.c_ubyte * 4096)()
        recv_len = DWORD(len(recv))
        result = self.api.SCardTransmit(self.handle, byref(send_pci), send, len(apdu), None, recv, byref(recv_len))
        if result != SCARD_S_SUCCESS:
            raise PcscError(f"APDU transport failed: {_hex_error(result)}")
        raw = bytes(recv[:recv_len.value])
        if len(raw) < 2:
            raise PcscError("Reader returned a malformed APDU response")
        return raw

    def transmit(self, apdu: bytes) -> bytes:
        raw = self.exchange(apdu)
        if raw[-2:] != b"\x90\x00":
            raise PcscError(f"APDU failed: SW={raw[-2:].hex().upper()}")
        return raw[:-2]

    def reader_command(self, apdu: bytes) -> bytes:
        """Send an ACR122U pseudo-APDU, with or without a card present.

        The LED command returns 90 + current LED state, not always 90 00.
        """
        if self.protocol:
            raw = self.exchange(apdu)
        else:
            send = (C.c_ubyte * len(apdu)).from_buffer_copy(apdu)
            recv = (C.c_ubyte * 256)()
            recv_len = DWORD()
            result = self.api.SCardControl(self.handle, IOCTL_CCID_ESCAPE, send,
                                           len(apdu), recv, len(recv), byref(recv_len))
            if result != SCARD_S_SUCCESS:
                raise PcscError(f"Reader escape command failed: {_hex_error(result)}")
            raw = bytes(recv[:recv_len.value])
        if len(raw) != 2 or raw[0] != 0x90:
            raise PcscError(f"Reader command failed: {raw.hex().upper() or 'empty response'}")
        return raw

class Pcsc:
    def __init__(self):
        library = Path(__file__).resolve().parent.parent / "lib/libpcsclite.so.1"
        self.api = C.CDLL(str(library))
        self.api.SCardEstablishContext.argtypes = [DWORD, C.c_void_p, C.c_void_p, C.POINTER(SCARDCONTEXT)]
        self.api.SCardEstablishContext.restype = LONG
        self.api.SCardReleaseContext.argtypes = [SCARDCONTEXT]
        self.api.SCardListReaders.argtypes = [SCARDCONTEXT, C.c_char_p, C.c_char_p, C.POINTER(DWORD)]
        self.api.SCardListReaders.restype = LONG
        self.api.SCardConnect.argtypes = [SCARDCONTEXT, C.c_char_p, DWORD, DWORD, C.POINTER(SCARDHANDLE), C.POINTER(DWORD)]
        self.api.SCardConnect.restype = LONG
        self.api.SCardDisconnect.argtypes = [SCARDHANDLE, DWORD]
        self.api.SCardTransmit.argtypes = [SCARDHANDLE, C.POINTER(SCARD_IO_REQUEST), C.c_void_p, DWORD, C.c_void_p, C.c_void_p, C.POINTER(DWORD)]
        self.api.SCardTransmit.restype = LONG
        self.api.SCardControl.argtypes = [SCARDHANDLE, DWORD, C.c_void_p, DWORD,
                                          C.c_void_p, DWORD, C.POINTER(DWORD)]
        self.api.SCardControl.restype = LONG

    def _context(self):
        context = SCARDCONTEXT()
        result = self.api.SCardEstablishContext(SCARD_SCOPE_SYSTEM, None, None, byref(context))
        if result != SCARD_S_SUCCESS:
            raise PcscError(f"PC/SC service unavailable: {_hex_error(result)}")
        return context

    def readers(self):
        context = self._context()
        try:
            length = DWORD(0)
            result = self.api.SCardListReaders(context, None, None, byref(length))
            if C.c_uint32(result).value in (SCARD_E_UNKNOWN_READER, SCARD_E_NO_READERS_AVAILABLE):
                return []
            if result != SCARD_S_SUCCESS:
                raise PcscError(f"Could not list readers: {_hex_error(result)}")
            buffer = C.create_string_buffer(length.value)
            result = self.api.SCardListReaders(context, None, buffer, byref(length))
            if result != SCARD_S_SUCCESS:
                raise PcscError(f"Could not list readers: {_hex_error(result)}")
            return [item.decode("utf-8", "replace") for item in buffer.raw.split(b"\0") if item]
        finally:
            self.api.SCardReleaseContext(context)

    def connect(self, reader: str | None = None, direct: bool = False) -> Card:
        context = self._context()
        try:
            available = self.readers()
            if not available:
                raise PcscError("No PC/SC readers found")
            selected = reader or next((x for x in available if "ACR122" in x.upper()), available[0])
            handle, protocol = SCARDHANDLE(), DWORD()
            result = self.api.SCardConnect(context, selected.encode(),
                                           SCARD_SHARE_DIRECT if direct else SCARD_SHARE_SHARED,
                                           0 if direct else SCARD_PROTOCOL_T0 | SCARD_PROTOCOL_T1,
                                           byref(handle), byref(protocol))
            if C.c_uint32(result).value == SCARD_E_NO_SMARTCARD:
                raise PcscError("Reader found, but no card is present")
            if result != SCARD_S_SUCCESS:
                raise PcscError(f"Could not connect to card: {_hex_error(result)}")
            return Card(self.api, context, handle, 0 if direct else protocol.value, selected)
        except Exception:
            self.api.SCardReleaseContext(context)
            raise
