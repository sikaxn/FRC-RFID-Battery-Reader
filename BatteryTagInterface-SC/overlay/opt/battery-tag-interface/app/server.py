#!/usr/bin/env python3
"""Battery tag API and static Next.js site for SystemCore."""
from __future__ import annotations

import json
import math
import mimetypes
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock, Thread
from time import monotonic, sleep
from urllib.parse import unquote, urlparse

from battery import add_usage, normalize, timestamp, upsert_robot_usage
from ndef import (initialize_classic_1k, parse_text_record, read_user_area,
                  text_record, uid, unwrap_ndef_tlv, wrap_raw_ndef,
                  write_user_area)
from nt_link import NtLink
from pcsc import Pcsc, PcscError
from runtime import RuntimeStatus
from settings import STORE
from tracker import Tracker
from write_limit import WriteLimiter, WriteRateLimited
from write_queue import WriteQueue
import systemcore_state

ROOT = Path(__file__).parent
WEB_ROOT = ROOT.parent / "web"
VERSION = (ROOT / "version.txt").read_text().strip() if (ROOT / "version.txt").exists() else "development"
NFC_LOCK = Lock()
RUNTIME = RuntimeStatus()
TRACKER = Tracker()
WRITE_LIMITER = WriteLimiter()
WRITE_QUEUE = WriteQueue()
QUEUE_RETRY_AFTER = 0.0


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
    if STORE.get()["operatingMode"] == "automatic" and TRACKER.pending():
        raise ApiError("Automatic usage is pending; wait for its tag write before editing", 409)


def note_write_rate(count: int):
    RUNTIME.observe("highWriteRate", count > 5,
                    f"High tag write activity: {count} writes in one minute" if count > 5 else None,
                    "tag")


def operation(fn, action: str | None = None, automatic: bool = False):
    while True:
        if action:
            remaining = WRITE_LIMITER.remaining()
            if remaining > 0:
                sleep(min(remaining, 0.5))
                continue
        acquired = NFC_LOCK.acquire(timeout=10.0) if action else NFC_LOCK.acquire()
        if not acquired:
            raise ApiError("Reader is busy; retry after the current operation", 409)
        if action and WRITE_LIMITER.remaining() > 0:
            NFC_LOCK.release()
            continue
        break
    started = False
    try:
        if action and not automatic:
            manual_write_allowed()
        reader = STORE.get()["readerSelection"]
        card = Pcsc().connect(None if reader == "auto" else reader)
        try:
            if action:
                note_write_rate(WRITE_LIMITER.reserve())
                RUNTIME.begin_write(action)
                started = True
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


def write_battery(card, record, automatic: bool = False) -> dict:
    if not automatic:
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


def service_status() -> dict:
    automatic = STORE.get()["operatingMode"] == "automatic"
    count = WRITE_LIMITER.count_last_minute()
    note_write_rate(count)
    queued = WRITE_QUEUE.count()
    tracker_status = TRACKER.status(automatic)
    return {**RUNTIME.snapshot(VERSION), **tracker_status,
            "automaticPendingWrite": tracker_status["pendingWrite"],
            "pendingWrite": tracker_status["pendingWrite"] or queued > 0,
            "queuedWrite": queued > 0, "queuedCount": queued,
            "writesLastMinute": count, "writeRateWarning": count > 5,
            "writeCooldownSeconds": round(WRITE_LIMITER.remaining(), 1)}


def queue_record(build_record, action: str) -> dict:
    """Coalesce manual record edits without consuming a physical write slot."""
    if not NFC_LOCK.acquire(timeout=10.0):
        raise ApiError("Reader is busy; retry after the current operation", 409)
    try:
        manual_write_allowed()
        reader = STORE.get()["readerSelection"]
        card = Pcsc().connect(None if reader == "auto" else reader)
        try:
            present = read_battery(card)
            previous = WRITE_QUEUE.get(present["uid"])
            base = previous["record"] if previous and previous["record"] else present["battery"]
            desired = normalize(build_record(base))
            if not desired["sn"].strip():
                raise ValueError("Battery record needs a serial number")
            WRITE_QUEUE.replace_manual(present["uid"], present["battery"]["sn"],
                                       desired, action)
            RUNTIME.event("warning", f"{action} queued for battery {desired['sn']}", "tag")
            return {"uid": present["uid"], "battery": desired, "verified": False,
                    "queued": True}
        finally:
            card.close()
    except Exception as exc:
        if "authenticate" in str(exc).lower():
            RUNTIME.authentication_failure(exc)
        raise
    finally:
        NFC_LOCK.release()


def process_queued_write(card: dict | None) -> dict | None:
    """Apply the latest desired record when its tag is present and robot is disabled."""
    global QUEUE_RETRY_AFTER
    if card is None or WRITE_LIMITER.remaining() > 0 or monotonic() < QUEUE_RETRY_AFTER:
        return None
    job = WRITE_QUEUE.get(card["uid"])
    if job is None or not NFC_LOCK.acquire(blocking=False):
        return None
    reader_card = None
    started = False
    try:
        if systemcore_state.enabled_status()["enabled"] is not False:
            return None
        reader = STORE.get()["readerSelection"]
        reader_card = Pcsc().connect(None if reader == "auto" else reader)
        present = read_battery(reader_card)
        if present["uid"] != job["uid"] or present["battery"]["sn"] != job["expectedSerial"]:
            raise ApiError("Queued battery identity no longer matches the tag", 409)
        desired = normalize(job["record"] or present["battery"])
        intent = job.get("autoIntent")
        if intent:
            desired = upsert_robot_usage(desired, intent["id"], intent["when"],
                                         intent["energyKj"], intent["minimumVoltageV"])
        if present["battery"] != desired:
            if systemcore_state.enabled_status()["enabled"] is not False:
                return None
            note_write_rate(WRITE_LIMITER.reserve())
            RUNTIME.begin_write(job["action"])
            started = True
            write_battery(reader_card, desired, automatic=True)
            RUNTIME.finish_write(job["action"])
            started = False
        WRITE_QUEUE.remove(job["uid"], job["id"])
        if intent:
            TRACKER.committed(intent["id"], desired["sn"])
        QUEUE_RETRY_AFTER = 0.0
        RUNTIME.event("success", f"Queued record applied to battery {desired['sn']}", "tag")
        return {"uid": job["uid"], "battery": desired}
    except WriteRateLimited:
        return None
    except Exception as exc:
        QUEUE_RETRY_AFTER = monotonic() + 5.0
        if started:
            RUNTIME.finish_write(job["action"], exc)
        if job.get("autoIntent"):
            TRACKER.failed()
        if "authenticate" in str(exc).lower():
            RUNTIME.authentication_failure(exc)
        RUNTIME.observe("queuedWriteError", str(exc),
                        f"Queued tag write deferred: {exc}", "tag")
        return None
    finally:
        if reader_card is not None:
            reader_card.close()
        NFC_LOCK.release()


def tracking_loop():
    """Track robot sessions even when no robot library is running."""
    link = None
    next_link_attempt = 0.0
    next_card_scan = 0.0
    last_record_read = 0.0
    card = None
    while True:
        if link is None and monotonic() >= next_link_attempt:
            try:
                link = NtLink()
                RUNTIME.event("info", "NetworkTables service link started", "driver")
            except Exception as exc:
                RUNTIME.observe("ntLinkError", str(exc),
                                f"NetworkTables unavailable: {exc}", "driver")
                next_link_attempt = monotonic() + 10.0
        try:
            enabled = systemcore_state.enabled_status()["enabled"]
            settings = STORE.get()
            automatic = settings["operatingMode"] == "automatic"
            now = monotonic()
            if now >= next_card_scan:
                next_card_scan = now + (2.0 if automatic else 5.0)
                try:
                    present_uid = operation(uid)
                    if (card is None or card["uid"] != present_uid or
                            now - last_record_read >= 30.0):
                        try:
                            card = operation(read_battery)
                            last_record_read = now
                        except Exception:
                            card = None
                except Exception:
                    card = None
            if link is not None:
                try:
                    sample = link.read_driver()
                    if sample is not None:
                        TRACKER.accept_driver(sample, enabled)
                except (ValueError, TypeError) as exc:
                    RUNTIME.observe("driverSampleError", str(exc),
                                    f"Invalid Java driver sample: {exc}", "driver")
            intent = TRACKER.observe(card, enabled, automatic,
                                     settings["writeOnDisable"], trusted_timestamp())
            if intent is not None:
                try:
                    if WRITE_QUEUE.submit_auto(intent):
                        RUNTIME.event("warning", f"Automatic usage queued for battery {intent['serial']}", "tag")
                except Exception as exc:
                    TRACKER.failed()
                    RUNTIME.observe("automaticQueueError", str(exc),
                                    f"Could not queue automatic usage: {exc}", "tag")
            applied = process_queued_write(card)
            if applied is not None:
                card = applied
                last_record_read = monotonic()
            if link is not None:
                link.publish_state({"protocol": 1, "version": VERSION,
                                    "tagPresent": card is not None,
                                    "uid": card["uid"] if card else None,
                                    "battery": card["battery"] if card else None,
                                    "service": service_status()})
            driver_connected = TRACKER.status(automatic)["javaDriverConnected"]
            RUNTIME.observe("driverConnected", driver_connected,
                            "Java driver connected" if driver_connected is True else
                            "Java driver disconnected" if driver_connected is False else None,
                            "driver")
        except Exception as exc:
            RUNTIME.observe("trackingLoopError", str(exc),
                            f"Tracking loop error: {exc}", "service")
            if link is not None:
                try:
                    link.close()
                except Exception:
                    pass
                link = None
                next_link_attempt = monotonic() + 10.0
        sleep(1.0)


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
            if path == "/api/systemcore/team":
                return self.reply(systemcore_state.team_status())
            if path == "/api/service/status":
                return self.reply(service_status())
            if path == "/api/events":
                return self.reply({"events": RUNTIME.events()})
            if path == "/api/settings":
                return self.reply({"settings": STORE.get(), "capabilities": {
                    "automaticTracking": True, "javaDriver": True, "readerSelection": True,
                    "verifyWrites": True, "logging": True}})
            if path == "/api/read":
                return self.reply(operation(read_ndef))
            if path == "/api/battery/read":
                return self.reply(operation(read_battery))
            return self.reply({"error": "Not found"}, 404)
        except ApiError as exc:
            return self.reply({"error": str(exc)}, exc.status)
        except WriteRateLimited as exc:
            return self.reply({"error": str(exc), "retryAfterSeconds": exc.retry_after_seconds}, 429)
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
                result = operation(initialize, "Tag initialization")
                WRITE_QUEUE.remove(result["uid"])
                return self.reply(result)
            if path == "/api/battery/write":
                return self.reply(queue_record(lambda current: data.get("battery"),
                                               "Battery record write"), 202)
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

                return self.reply(queue_record(
                    lambda current: add_usage(current, int(device), extra, voltage, when),
                    "Manual usage write"), 202)
            if path == "/api/battery/status":
                note = int(data.get("n"))
                if note not in range(4):
                    raise ValueError("Battery status must be 0, 1, 2, or 3")

                return self.reply(queue_record(lambda current: {**current, "n": note},
                                               "Battery status write"), 202)
            if path == "/api/write-raw":
                value = "".join(str(data.get("hex", "")).split())
                if len(value) % 2:
                    raise ValueError("Hex must contain pairs of digits")
                message = bytes.fromhex(value)
            elif path == "/api/write-text":
                message = text_record(str(data.get("text", "")))
            else:
                return self.reply({"error": "Not found"}, 404)
            result = operation(lambda card: write_raw(card, message), "Raw NDEF write")
            WRITE_QUEUE.remove(result["uid"])
            return self.reply(result)
        except ApiError as exc:
            return self.reply({"error": str(exc)}, exc.status)
        except WriteRateLimited as exc:
            return self.reply({"error": str(exc), "retryAfterSeconds": exc.retry_after_seconds}, 429)
        except (PcscError, OSError) as exc:
            return self.reply({"error": str(exc)}, 503)
        except (ValueError, TypeError) as exc:
            return self.reply({"error": str(exc)}, 400)
        except Exception as exc:
            return self.reply({"error": str(exc)}, 500)


if __name__ == "__main__":
    Thread(target=tracking_loop, name="battery-tracker", daemon=True).start()
    ThreadingHTTPServer(("", 7520), Handler).serve_forever()
