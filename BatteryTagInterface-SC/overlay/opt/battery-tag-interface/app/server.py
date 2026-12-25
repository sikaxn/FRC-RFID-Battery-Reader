#!/usr/bin/env python3
"""Battery tag API and static Next.js site for SystemCore."""
from __future__ import annotations

import json
import math
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import unquote, urlparse

from battery import add_usage, normalize, timestamp
from ndef import (initialize_classic_1k, parse_text_record, read_user_area,
                  text_record, uid, unwrap_ndef_tlv, wrap_raw_ndef,
                  write_user_area)
from pcsc import Pcsc, PcscError
from runtime import RuntimeStatus
from settings import STORE
import systemcore_state

ROOT = Path(__file__).parent
WEB_ROOT = ROOT.parent / "web"
VERSION = (ROOT / "version.txt").read_text().strip() if (ROOT / "version.txt").exists() else "development"
NFC_LOCK = Lock()
RUNTIME = RuntimeStatus()


class ApiError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.status = status


def trusted_timestamp() -> str:
    return timestamp() if systemcore_state.clock_status()["valid"] is True else "0000000000"


def manual_write_allowed():
    enabled = systemcore_state.enabled_status()["enabled"]
    if enabled is True:
        raise ApiError("Tag editing is locked while the robot is enabled", 409)
    if enabled is None:
        raise ApiError("Robot enable state is unavailable; tag editing is locked", 503)


def operation(fn, action: str | None = None):
    acquired = NFC_LOCK.acquire(blocking=action is None)
    if not acquired:
        raise ApiError("Reader is busy; retry after the current operation", 409)
    started = False
    try:
        if action:
            manual_write_allowed()
            RUNTIME.begin_write(action)
            started = True
        reader = STORE.get()["readerSelection"]
        card = Pcsc().connect(None if reader == "auto" else reader)
        try:
            result = fn(card)
        finally:
            card.close()
        if started:
            RUNTIME.finish_write(action)
        return result
    except Exception as exc:
        if "authenticate" in str(exc).lower():
            RUNTIME.authentication_failure(exc)
        if started:
            RUNTIME.finish_write(action, exc)
        raise
    finally:
        NFC_LOCK.release()


def read_ndef(card) -> dict:
    raw = read_user_area(card)
    message = unwrap_ndef_tlv(raw)
    return {"uid": uid(card), "ndefHex": message.hex().upper(),
            "text": parse_text_record(message), "userAreaHex": raw.hex().upper()}


def read_battery(card) -> dict:
    result = read_ndef(card)
    if result["text"] is None:
        raise ValueError("Tag contains NDEF but not a Text battery record")
    data = json.loads(result["text"])
    if not isinstance(data, dict):
        raise ValueError("Battery record must be a JSON object")
    result["battery"] = normalize(data)
    return result


def write_battery(card, record) -> dict:
    manual_write_allowed()
    if not isinstance(record, dict) or not str(record.get("sn", "")).strip():
        raise ValueError("Battery record needs a serial number")
    record = normalize(record)
    card_uid = uid(card)
    message = text_record(json.dumps(record, separators=(",", ":"), ensure_ascii=False))
    write_user_area(card, wrap_raw_ndef(message))
    verify = STORE.get()["verifyWrites"]
    if verify:
        actual = read_battery(card)
        if actual["uid"] != card_uid or actual["battery"] != record:
            raise RuntimeError("Battery record read-back did not match the write")
    return {"uid": card_uid, "battery": record, "verified": verify}


def write_raw(card, message: bytes) -> dict:
    manual_write_allowed()
    if not message:
        raise ValueError("NDEF message cannot be empty")
    card_uid = uid(card)
    write_user_area(card, wrap_raw_ndef(message))
    verify = STORE.get()["verifyWrites"]
    if verify:
        actual = read_ndef(card)
        if actual["uid"] != card_uid or actual["ndefHex"] != message.hex().upper():
            raise RuntimeError("NDEF read-back did not match the write")
    return {"uid": card_uid, "writtenBytes": len(message), "verified": verify}


def reader_status() -> dict:
    readers = Pcsc().readers()
    RUNTIME.observe("readers", tuple(readers),
                    f"NFC reader connected: {readers[0]}" if readers else "NFC reader disconnected", "reader")
    card_uid, error = None, None
    if readers:
        try:
            card_uid = operation(uid)
        except Exception as exc:
            error = str(exc)
    RUNTIME.observe("tag", card_uid,
                    f"Battery tag {card_uid} detected" if card_uid else "Battery tag removed", "tag")
    return {"readers": readers, "cardPresent": card_uid is not None,
            "uid": card_uid, "error": error}


def systemcore_status() -> dict:
    result = systemcore_state.snapshot()
    enabled = result["robotEnabled"]["enabled"]
    running = result["robotService"]["running"]
    valid = result["clock"]["valid"]
    RUNTIME.observe("robotEnabled", enabled,
                    "Robot enabled" if enabled else "Robot disabled" if enabled is False else "Robot state unavailable")
    RUNTIME.observe("robotService", running,
                    "Robot service running" if running else "Robot service stopped" if running is False else "Robot service state unavailable")
    RUNTIME.observe("clockValid", valid,
                    "System time valid" if valid else "System time untrusted" if valid is False else "System time unavailable")
    return result


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        if STORE.get()["logging"] == "debug" or not self.path.startswith("/api/"):
            print(fmt % args, flush=True)

    def reply(self, body, status=200):
        raw = json.dumps(body).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length < 0 or length > 65536:
            raise ApiError("Request body is too large", 413)
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise ValueError("Request body must be a JSON object")
        return data

    def serve_static(self, path: str):
        target = (WEB_ROOT / unquote(path).lstrip("/")).resolve()
        if not target.is_relative_to(WEB_ROOT.resolve()):
            return self.reply({"error": "Not found"}, 404)
        if target.is_dir():
            target /= "index.html"
        if not target.is_file():
            return self.reply({"error": "Not found"}, 404)
        raw = target.read_bytes()
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "public, max-age=31536000, immutable" if path.startswith("/_next/static/") else "no-store")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = urlparse(self.path).path
        if not path.startswith("/api/"):
            return self.serve_static(path)
        try:
            if path == "/api/status":
                return self.reply(reader_status())
            if path == "/api/systemcore/status":
                return self.reply(systemcore_status())
            if path == "/api/service/status":
                return self.reply(RUNTIME.snapshot(VERSION))
            if path == "/api/events":
                return self.reply({"events": RUNTIME.events()})
            if path == "/api/settings":
                return self.reply({"settings": STORE.get(), "capabilities": {
                    "automaticTracking": False, "powerDistribution": False,
                    "javaDriver": False, "readerSelection": True,
                    "verifyWrites": True, "logging": True}})
            if path == "/api/read":
                return self.reply(operation(read_ndef))
            if path == "/api/battery/read":
                return self.reply(operation(read_battery))
            return self.reply({"error": "Not found"}, 404)
        except ApiError as exc:
            return self.reply({"error": str(exc)}, exc.status)
        except (PcscError, OSError) as exc:
            return self.reply({"error": str(exc)}, 503)
        except (ValueError, TypeError) as exc:
            return self.reply({"error": str(exc)}, 400)
        except Exception as exc:
            return self.reply({"error": str(exc)}, 500)

    def do_POST(self):
        path = urlparse(self.path).path
        try:
            data = self.body()
            if path == "/api/settings":
                result = STORE.save(data)
                RUNTIME.event("info", "Service settings updated", "settings")
                return self.reply({"settings": result})
            if path == "/api/battery/init":
                serial = str(data.get("sn", "")).strip()
                if not serial or len(serial) > 64:
                    raise ValueError("A serial number of at most 64 characters is required")
                note = int(data.get("n", 0))
                if note not in range(4):
                    raise ValueError("Battery status must be 0, 1, 2, or 3")
                first_use = data.get("fu") or trusted_timestamp()
                if not isinstance(first_use, str) or not re.fullmatch(r"\d{10}", first_use):
                    raise ValueError("First-use time must be YYMMDDHHMM in UTC")

                def initialize(card):
                    manual_write_allowed()
                    initialize_classic_1k(card)
                    return write_battery(card, {"sn": serial, "fu": first_use,
                                                "cc": 0, "n": note, "u": []})
                return self.reply(operation(initialize, "Tag initialization"))
            if path == "/api/battery/write":
                return self.reply(operation(lambda card: write_battery(card, data.get("battery")),
                                            "Battery record write"))
            if path == "/api/battery/usage":
                device = data.get("device")
                device = {"robot": 1, "charger": 2}.get(str(device).lower(), device)
                if int(device) not in (1, 2):
                    raise ValueError("Device must be robot or charger")
                extra = int(data.get("extra", 0))
                voltage = float(data.get("voltage", 0))
                if extra < 0 or not math.isfinite(voltage) or voltage < 0:
                    raise ValueError("Energy and voltage must be nonnegative")
                when = trusted_timestamp()

                def usage(card):
                    current = read_battery(card)["battery"]
                    return write_battery(card, add_usage(current, int(device), extra, voltage, when))
                return self.reply(operation(usage, "Manual usage write"))
            if path == "/api/battery/status":
                note = int(data.get("n"))
                if note not in range(4):
                    raise ValueError("Battery status must be 0, 1, 2, or 3")

                def set_status(card):
                    current = read_battery(card)["battery"]
                    current["n"] = note
                    return write_battery(card, current)
                return self.reply(operation(set_status, "Battery status write"))
            if path == "/api/write-raw":
                value = "".join(str(data.get("hex", "")).split())
                if len(value) % 2:
                    raise ValueError("Hex must contain pairs of digits")
                message = bytes.fromhex(value)
            elif path == "/api/write-text":
                message = text_record(str(data.get("text", "")))
            else:
                return self.reply({"error": "Not found"}, 404)
            return self.reply(operation(lambda card: write_raw(card, message), "Raw NDEF write"))
        except ApiError as exc:
            return self.reply({"error": str(exc)}, exc.status)
        except (PcscError, OSError) as exc:
            return self.reply({"error": str(exc)}, 503)
        except (ValueError, TypeError) as exc:
            return self.reply({"error": str(exc)}, 400)
        except Exception as exc:
            return self.reply({"error": str(exc)}, 500)


if __name__ == "__main__":
    ThreadingHTTPServer(("", 7520), Handler).serve_forever()
