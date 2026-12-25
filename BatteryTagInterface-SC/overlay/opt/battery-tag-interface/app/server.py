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
from battery_cache import LastBatteryCache
from boot_tag import BootTagGuard, TagSwappedError
from ndef import (initialize_classic_1k, parse_text_record, read_user_area,
                  text_record, uid, unwrap_ndef_tlv, wrap_raw_ndef,
                  write_user_area)
from nt_link import NtLink
from pcsc import Pcsc, PcscError
import reader_feedback
from reader_indicator import ReaderIndicator, choose_light
from runtime import RuntimeStatus
from settings import STORE
from tracker import DriverVersionMismatch, Tracker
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
BOOT_TAG = BootTagGuard()
LAST_BATTERY = LastBatteryCache()
INDICATOR = ReaderIndicator()
QUEUE_RETRY_AFTER = 0.0
LAST_ALERT_BEEP_AT = 0.0


class ApiError(Exception):
    def __init__(self, message: str, status: int, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


class BatteryTagFormatError(ValueError):
    """A card is present, but it is not an initialized battery tag."""


INVALID_TAG_MESSAGE = ("This tag has no readable battery record. Inspect it in Tag "
                       "Maintenance; a compatible MIFARE Classic 1K tag may need initialization")


def trusted_timestamp() -> str:
    return timestamp() if systemcore_state.clock_status()["valid"] is True else "0000000000"


def manual_write_allowed(allow_pending: bool = False):
    enabled = systemcore_state.enabled_status()["enabled"]
    if enabled is True:
        raise ApiError("Tag editing is locked while the robot is enabled", 409)
    if enabled is None:
        raise ApiError("Robot enable state is unavailable; tag editing is locked", 503)
    if not allow_pending and STORE.get()["operatingMode"] == "automatic" and TRACKER.pending():
        raise ApiError("Automatic usage is pending; wait for its tag write before editing", 409)


def note_write_rate(count: int):
    RUNTIME.observe("highWriteRate", count > 5,
                    f"High tag write activity: {count} writes in one minute" if count > 5 else None,
                    "tag")


def tag_temporarily_missing(error: Exception) -> bool:
    if not isinstance(error, PcscError):
        return False
    message = str(error).lower()
    return any(part in message for part in (
        "no card is present", "0x8010000c", "0x80100067", "0x80100068", "0x80100069"))


def selected_reader() -> str | None:
    reader = STORE.get()["readerSelection"]
    return None if reader == "auto" else reader


def reader_signal(kind: str, card=None):
    """Best effort: feedback never changes the outcome of a tag operation."""
    global LAST_ALERT_BEEP_AT
    try:
        if (kind in ("invalid", "error") and LAST_ALERT_BEEP_AT > 0 and
                monotonic() - LAST_ALERT_BEEP_AT < 30.0):
            reader_feedback.set_led("red", selected_reader(), card)
        else:
            reader_feedback.signal(kind, selected_reader(), card)
            if kind in ("invalid", "error"):
                LAST_ALERT_BEEP_AT = monotonic()
        INDICATOR.invalidate()
    except (PcscError, OSError) as exc:
        RUNTIME.observe("readerFeedbackError", str(exc),
                        f"Reader feedback unavailable: {exc}", "reader")


def reader_led(color: str, card=None):
    try:
        reader_feedback.set_led(color, selected_reader(), card)
        INDICATOR.invalidate()
    except (PcscError, OSError) as exc:
        RUNTIME.observe("readerFeedbackError", str(exc),
                        f"Reader feedback unavailable: {exc}", "reader")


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
            manual_write_allowed(allow_pending=action == "Tag initialization")
        card = Pcsc().connect(selected_reader())
        try:
            if action and action != "Tag initialization":
                try:
                    valid = read_known_battery(card)
                except BatteryTagFormatError:
                    reader_signal("invalid", card)
                    raise
                BOOT_TAG.require(valid["uid"])
            if action:
                note_write_rate(WRITE_LIMITER.reserve())
                RUNTIME.begin_write(action)
                started = True
                reader_led("amber", card)
            try:
                result = fn(card)
            except Exception:
                if started:
                    reader_signal("error", card)
                raise
            if started:
                reader_signal("written", card)
        finally:
            card.close()
        if started:
            RUNTIME.finish_write(action)
            if isinstance(result, dict) and result.get("uid") and result.get("battery"):
                BOOT_TAG.update_serial(result["uid"], result["battery"]["sn"])
        return result
    except Exception as exc:
        if "authenticate" in str(exc).lower() or "authenticate" in str(exc.__cause__).lower():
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
    try:
        result = read_ndef(card)
    except PcscError as exc:
        if str(exc).startswith("APDU failed: SW="):
            raise BatteryTagFormatError(INVALID_TAG_MESSAGE) from exc
        raise
    except RuntimeError as exc:
        if "authenticate" in str(exc).lower():
            raise BatteryTagFormatError(INVALID_TAG_MESSAGE) from exc
        raise
    except ValueError as exc:
        raise BatteryTagFormatError(INVALID_TAG_MESSAGE) from exc
    try:
        data = json.loads(result["text"]) if result["text"] is not None else None
        if not isinstance(data, dict) or not {"sn", "fu", "cc", "n", "u"} <= data.keys():
            raise ValueError("Missing battery fields")
        if (not isinstance(data["sn"], str) or not 1 <= len(data["sn"].strip()) <= 64
                or not isinstance(data["fu"], str) or not re.fullmatch(r"\d{10}", data["fu"])
                or type(data["cc"]) is not int or data["cc"] < 0
                or type(data["n"]) is not int or data["n"] not in range(4)
                or not isinstance(data["u"], list)):
            raise ValueError("Invalid battery fields")
        for entry in data["u"]:
            if (not isinstance(entry, dict) or not {"i", "t", "d", "e", "v"} <= entry.keys()
                    or type(entry["i"]) is not int or entry["i"] < 1
                    or not isinstance(entry["t"], str) or not re.fullmatch(r"\d{10}", entry["t"])
                    or type(entry["d"]) is not int or entry["d"] not in (0, 1, 2)
                    or type(entry["e"]) is not int or entry["e"] < 0
                    or isinstance(entry["v"], bool) or not isinstance(entry["v"], (int, float))
                    or not math.isfinite(entry["v"]) or entry["v"] < 0):
                raise ValueError("Invalid battery usage")
        result["battery"] = normalize(data)
    except (ValueError, TypeError, KeyError) as exc:
        raise BatteryTagFormatError(INVALID_TAG_MESSAGE) from exc
    return result


def read_known_battery(card) -> dict:
    result = read_battery(card)
    BOOT_TAG.observe_valid(result["uid"], result["battery"]["sn"])
    LAST_BATTERY.observe(result)
    return result


def scan_known_battery(card, announce_success: bool, announce_failure: bool) -> dict:
    try:
        result = read_known_battery(card)
    except BatteryTagFormatError:
        if announce_failure:
            reader_signal("invalid", card)
        raise
    except Exception:
        if announce_failure:
            reader_signal("error", card)
        raise
    if announce_success:
        needs_attention = BOOT_TAG.status()["tagSwapped"] or result["battery"]["n"] == 2
        reader_signal("error" if needs_attention else "identified", card)
    return result


def write_battery(card, record, automatic: bool = False,
                  allow_pending: bool = False) -> dict:
    if not automatic:
        manual_write_allowed(allow_pending=allow_pending)
    if not isinstance(record, dict) or not str(record.get("sn", "")).strip():
        raise ValueError("Battery record needs a serial number")
    record = normalize(record)
    card_uid = uid(card)
    if not allow_pending:
        BOOT_TAG.require(card_uid)
    message = text_record(json.dumps(record, separators=(",", ":"), ensure_ascii=False))
    write_user_area(card, wrap_raw_ndef(message))
    verify = STORE.get()["verifyWrites"]
    if verify:
        actual = read_battery(card)
        if actual["uid"] != card_uid or actual["battery"] != record:
            raise RuntimeError("Battery record read-back did not match the write")
    result = {"uid": card_uid, "battery": record, "verified": verify}
    LAST_BATTERY.observe(result)
    return result


def write_raw(card, message: bytes) -> dict:
    manual_write_allowed()
    if not message:
        raise ValueError("NDEF message cannot be empty")
    card_uid = uid(card)
    BOOT_TAG.require(card_uid)
    write_user_area(card, wrap_raw_ndef(message))
    verify = STORE.get()["verifyWrites"]
    if verify:
        actual = read_ndef(card)
        if actual["uid"] != card_uid or actual["ndefHex"] != message.hex().upper():
            raise RuntimeError("NDEF read-back did not match the write")
    LAST_BATTERY.forget_uid(card_uid)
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
    BOOT_TAG.observe_uid(card_uid)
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
    settings = STORE.get()
    automatic = settings["operatingMode"] == "automatic"
    count = WRITE_LIMITER.count_last_minute()
    note_write_rate(count)
    queued = WRITE_QUEUE.count()
    tracker_status = TRACKER.status(automatic)
    if not settings["enforceDriverVersion"]:
        tracker_status["driverVersionMismatch"] = False
    return {**RUNTIME.snapshot(VERSION), **tracker_status, **BOOT_TAG.status(),
            "readerLight": INDICATOR.snapshot(),
            "driverExpectedVersion": VERSION,
            "automaticPendingWrite": tracker_status["pendingWrite"],
            "pendingWrite": tracker_status["pendingWrite"] or queued > 0,
            "queuedWrite": queued > 0, "queuedCount": queued,
            "writesLastMinute": count, "writeRateWarning": count > 5,
            "writeCooldownSeconds": round(WRITE_LIMITER.remaining(), 1)}


def queue_record(build_record, action: str) -> dict:
    """Write now when a slot is free; otherwise retain the latest record."""
    if not NFC_LOCK.acquire(timeout=10.0):
        raise ApiError("Reader is busy; retry after the current operation", 409)
    try:
        manual_write_allowed()
        card = Pcsc().connect(selected_reader())
        try:
            try:
                present = read_known_battery(card)
            except BatteryTagFormatError:
                reader_signal("invalid", card)
                raise
            BOOT_TAG.require(present["uid"])
            previous = WRITE_QUEUE.get(present["uid"])
            base = previous["record"] if previous and previous["record"] else present["battery"]
            desired = normalize(build_record(base))
            if not desired["sn"].strip():
                raise ValueError("Battery record needs a serial number")
            WRITE_QUEUE.replace_manual(present["uid"], present["battery"]["sn"],
                                       desired, action)
            pending = {"uid": present["uid"], "battery": desired,
                       "verified": False, "queued": True}
        finally:
            card.close()
    except Exception as exc:
        if "authenticate" in str(exc).lower() or "authenticate" in str(exc.__cause__).lower():
            RUNTIME.authentication_failure(exc)
        raise
    finally:
        NFC_LOCK.release()
    if WRITE_LIMITER.remaining() == 0:
        applied = process_queued_write(pending, wait_for_lock=True)
        if applied is not None:
            return {**applied, "queued": False}
    RUNTIME.event("warning", f"{action} queued for battery {desired['sn']}", "tag")
    return pending


def override_tag(target_uid: str) -> dict:
    if systemcore_state.enabled_status()["enabled"] is not False:
        raise ApiError("Disable the robot before overriding the battery tag", 409)
    if not NFC_LOCK.acquire(timeout=10.0):
        raise ApiError("Reader is busy; try again", 409)
    try:
        card = Pcsc().connect(selected_reader())
        try:
            present = read_battery(card)
            if present["uid"] != target_uid:
                raise ApiError("The tag changed while confirming the override; read it again", 409)
            previous_uid = BOOT_TAG.status()["expectedTagUid"]
            changed = BOOT_TAG.override(present["uid"], present["battery"]["sn"])
            LAST_BATTERY.observe(present)
            if changed:
                TRACKER.reset_for_tag_override()
                if previous_uid:
                    WRITE_QUEUE.remove(previous_uid)
            RUNTIME.event("warning", f"Battery tag override accepted for UID {target_uid}", "tag")
            return BOOT_TAG.status()
        finally:
            card.close()
    finally:
        NFC_LOCK.release()


def process_queued_write(card: dict | None, wait_for_lock: bool = False) -> dict | None:
    """Apply the latest desired record when its tag is present and robot is disabled."""
    global QUEUE_RETRY_AFTER
    if card is None:
        waiting = WRITE_QUEUE.count() > 0
        RUNTIME.observe("queuedTagMissing", waiting,
                        "Queued write waiting for its battery tag to return" if waiting else None,
                        "tag", level="warning")
        return None
    if WRITE_LIMITER.remaining() > 0 or monotonic() < QUEUE_RETRY_AFTER:
        return None
    if WRITE_QUEUE.get(card["uid"]) is None:
        return None
    RUNTIME.observe("queuedTagMissing", False, None, "tag")
    acquired = NFC_LOCK.acquire(timeout=10.0) if wait_for_lock else NFC_LOCK.acquire(blocking=False)
    if not acquired:
        return None
    reader_card = None
    started = False
    job = None
    try:
        if WRITE_LIMITER.remaining() > 0:
            return None
        job = WRITE_QUEUE.get(card["uid"])
        if job is None:
            return None
        if job.get("autoIntent") and not TRACKER.owns_intent(job["autoIntent"]):
            WRITE_QUEUE.remove(job["uid"], job["id"])
            RUNTIME.event("warning", "Discarded obsolete automatic usage write", "tag")
            return None
        if systemcore_state.enabled_status()["enabled"] is not False:
            return None
        reader_card = Pcsc().connect(selected_reader())
        try:
            present = read_known_battery(reader_card)
        except BatteryTagFormatError:
            reader_signal("invalid", reader_card)
            raise
        BOOT_TAG.require(present["uid"])
        if present["uid"] != job["uid"] or present["battery"]["sn"] != job["expectedSerial"]:
            raise ApiError("Queued battery identity no longer matches the tag", 409)
        intent = job.get("autoIntent")
        if intent and not TRACKER.validate_recovery(intent, present["battery"]):
            WRITE_QUEUE.remove(job["uid"], job["id"])
            return None
        desired = normalize(job["record"] or present["battery"])
        if intent:
            desired = upsert_robot_usage(desired, intent["id"], intent["when"],
                                         intent["energyKj"], intent["minimumVoltageV"])
        result = {"uid": job["uid"], "battery": desired, "verified": True}
        if present["battery"] != desired:
            if systemcore_state.enabled_status()["enabled"] is not False:
                return None
            note_write_rate(WRITE_LIMITER.reserve())
            RUNTIME.begin_write(job["action"])
            started = True
            reader_led("amber", reader_card)
            result = write_battery(reader_card, desired, automatic=True)
            RUNTIME.finish_write(job["action"])
            started = False
            reader_signal("written", reader_card)
        WRITE_QUEUE.remove(job["uid"], job["id"])
        if intent:
            TRACKER.committed(intent["id"], desired["sn"], intent.get("phase", "final"))
        BOOT_TAG.update_serial(job["uid"], desired["sn"])
        QUEUE_RETRY_AFTER = 0.0
        RUNTIME.event("success", f"Queued record applied to battery {desired['sn']}", "tag")
        return result
    except WriteRateLimited:
        return None
    except Exception as exc:
        missing = tag_temporarily_missing(exc)
        QUEUE_RETRY_AFTER = monotonic() + (1.0 if missing else 5.0)
        if started and job is not None:
            RUNTIME.finish_write(job["action"], exc)
            if reader_card is not None and not missing:
                reader_signal("error", reader_card)
        if job is not None and job.get("autoIntent") and not missing:
            TRACKER.failed()
        if missing:
            RUNTIME.observe("queuedTagMissing", True,
                            "Tag moved during a queued write; waiting for the same tag to return",
                            "tag", level="warning")
            return None
        if "authenticate" in str(exc).lower() or "authenticate" in str(exc.__cause__).lower():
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
    feedback_reader = None
    feedback_retry_at = 0.0
    last_scanned_uid = None
    scan_failed = False
    scan_failure_kind = None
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
                    available = Pcsc().readers()
                    selected = selected_reader() or next((name for name in available if
                                                         reader_feedback.is_supported(name)),
                                                        available[0] if available else None)
                    if selected != feedback_reader and selected and now >= feedback_retry_at:
                        if NFC_LOCK.acquire(blocking=False):
                            try:
                                transport = reader_feedback.configure(selected)
                                feedback_reader = selected
                                RUNTIME.event("info", f"ACR122U reader feedback ready ({transport})", "reader")
                            except (PcscError, OSError) as exc:
                                feedback_retry_at = now + 30.0
                                RUNTIME.observe("readerFeedbackSetupError", str(exc),
                                                f"Reader feedback setup deferred: {exc}", "reader")
                            finally:
                                NFC_LOCK.release()
                    if selected not in available:
                        feedback_reader = None
                except (PcscError, OSError):
                    pass
                try:
                    present_uid = operation(uid)
                    BOOT_TAG.observe_uid(present_uid)
                    newly_seen = present_uid != last_scanned_uid
                    last_scanned_uid = present_uid
                    if (card is None or card["uid"] != present_uid or
                            now - last_record_read >= 30.0):
                        try:
                            card = operation(lambda handle: scan_known_battery(
                                handle, newly_seen, newly_seen or not scan_failed))
                            last_record_read = now
                            scan_failed = False
                            scan_failure_kind = None
                        except BatteryTagFormatError:
                            scan_failed = True
                            scan_failure_kind = "invalid"
                            card = None
                        except Exception:
                            scan_failed = True
                            scan_failure_kind = "read_error"
                            card = None
                except Exception:
                    if last_scanned_uid is not None:
                        if NFC_LOCK.acquire(blocking=False):
                            try:
                                reader_led("off")
                            finally:
                                NFC_LOCK.release()
                    last_scanned_uid = None
                    scan_failed = False
                    scan_failure_kind = None
                    card = None
                    BOOT_TAG.observe_uid(None)
            if link is not None:
                try:
                    sample = link.read_driver()
                    if sample is not None:
                        TRACKER.accept_driver(sample, enabled,
                                              VERSION if settings["enforceDriverVersion"] else None)
                except DriverVersionMismatch as exc:
                    RUNTIME.observe("driverVersionMismatch", str(exc), str(exc),
                                    "driver", level="error")
                except (ValueError, TypeError) as exc:
                    RUNTIME.observe("driverSampleError", str(exc),
                                    f"Invalid robot driver sample: {exc}", "driver")
            tag_state = BOOT_TAG.status()
            tracking_card = (card if card and card["uid"] == tag_state["currentTagUid"]
                             and not tag_state["tagSwapped"] else None)
            intent = TRACKER.observe(tracking_card, enabled, automatic,
                                     settings["writeOnDisable"], trusted_timestamp(),
                                     settings["writeOnBoot"])
            conflict = TRACKER.take_recovery_conflict()
            if conflict:
                if card is not None:
                    WRITE_QUEUE.remove(card["uid"])
                RUNTIME.event("warning", conflict, "tag")
            if intent is not None:
                try:
                    if WRITE_QUEUE.submit_auto(intent):
                        RUNTIME.event("warning", f"Automatic usage queued for battery {intent['serial']}", "tag")
                except Exception as exc:
                    TRACKER.failed()
                    RUNTIME.observe("automaticQueueError", str(exc),
                                    f"Could not queue automatic usage: {exc}", "tag")
            applied = process_queued_write(tracking_card)
            late_conflict = TRACKER.take_recovery_conflict()
            if late_conflict:
                RUNTIME.event("warning", late_conflict, "tag")
                card = None
                next_card_scan = 0.0
            if applied is not None:
                card = applied
                last_record_read = monotonic()
            if link is not None:
                link.publish_state({"protocol": 1, "version": VERSION,
                                    **LAST_BATTERY.nt_state(card, last_scanned_uid),
                                    "service": service_status()})
            driver_connected = TRACKER.status(automatic)["javaDriverConnected"]
            RUNTIME.observe("driverConnected", driver_connected,
                            "Robot driver connected" if driver_connected is True else
                            "Robot driver disconnected" if driver_connected is False else None,
                            "driver")
            tracker_state = TRACKER.status(automatic)
            last_write = RUNTIME.snapshot(VERSION)["lastWrite"]
            INDICATOR.set_state(choose_light(
                reader_ready=feedback_reader is not None,
                automatic=automatic, tag_uid=last_scanned_uid,
                tag_error=scan_failure_kind, tag_swapped=tag_state["tagSwapped"],
                battery_status=card["battery"]["n"] if card else None,
                writing=RUNTIME.snapshot(VERSION)["writeInProgress"],
                write_failed=bool(last_write and last_write["status"] == "failed"),
                queued=WRITE_QUEUE.count() > 0,
                high_write_rate=WRITE_LIMITER.count_last_minute() > 5,
                recovery_conflict=bool(tracker_state["recoveryConflict"]),
                driver_mismatch=settings["enforceDriverVersion"] and tracker_state["driverVersionMismatch"],
                robot_state_unknown=enabled is None), feedback_reader,
                tag_present=last_scanned_uid is not None)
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


def indicator_loop():
    """Refresh attention flashes without slowing robot/session tracking."""
    retry_after = 0.0
    while True:
        if monotonic() >= retry_after and INDICATOR.due() and NFC_LOCK.acquire(blocking=False):
            try:
                INDICATOR.apply()
            except (PcscError, OSError) as exc:
                retry_after = monotonic() + 5.0
                RUNTIME.observe("readerIndicatorError", str(exc),
                                f"Reader light update deferred: {exc}", "reader")
            finally:
                NFC_LOCK.release()
        sleep(0.1)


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
                    "automaticTracking": True, "writeOnBoot": True,
                    "javaDriver": True, "readerSelection": True,
                    "verifyWrites": True, "logging": True,
                    "enforceDriverVersion": True, "readerFeedback": True}})
            if path == "/api/read":
                return self.reply(operation(read_ndef))
            if path == "/api/battery/read":
                return self.reply(operation(read_known_battery))
            if path == "/api/battery/last":
                return self.reply(LAST_BATTERY.snapshot())
            return self.reply({"error": "Not found"}, 404)
        except ApiError as exc:
            return self.reply({"error": str(exc), **({"code": exc.code} if exc.code else {})}, exc.status)
        except TagSwappedError as exc:
            return self.reply({"error": str(exc), "code": "tag_swapped"}, 409)
        except BatteryTagFormatError as exc:
            return self.reply({"error": str(exc), "code": "invalid_battery_tag"}, 422)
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
            if path == "/api/reader/feedback":
                action = data.get("action")
                color = data.get("color")
                if (action not in ("beep", "led", "flash", "state") or
                        (action == "led" and color not in reader_feedback.COLORS) or
                        (action == "flash" and color not in ("red", "amber"))):
                    raise ValueError("Choose beep, LED state, a solid color, or a red/amber flash")
                if not NFC_LOCK.acquire(timeout=2.0):
                    raise ApiError("Reader is busy; try the test again", 409)
                try:
                    reader = selected_reader()
                    if action == "beep":
                        transport = reader_feedback.test_beep(reader)
                    elif action == "state":
                        current_color = reader_feedback.read_led(reader)
                        transport = "escape"
                    elif action == "flash":
                        transport = reader_feedback.set_led(color, reader)
                        INDICATOR.preview(color, flash=True)
                    else:
                        transport = reader_feedback.set_led(color, reader)
                        INDICATOR.preview(color)
                finally:
                    NFC_LOCK.release()
                return self.reply({"ok": True, "action": action,
                                   "transport": transport,
                                   **({"currentColor": current_color} if action == "state" else {}),
                                   **({"color": color} if action in ("led", "flash") else {})})
            if path == "/api/tag/override":
                target = data.get("uid")
                if not isinstance(target, str) or not re.fullmatch(r"[0-9A-F]{8,20}", target):
                    raise ValueError("A current tag UID is required")
                return self.reply(override_tag(target))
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
                    manual_write_allowed(allow_pending=True)
                    initialize_classic_1k(card)
                    return write_battery(card, {"sn": serial, "fu": first_use,
                                                "cc": 0, "n": note, "u": []},
                                         allow_pending=True)
                result = operation(initialize, "Tag initialization")
                previous_uid = BOOT_TAG.status()["expectedTagUid"]
                BOOT_TAG.override(result["uid"], result["battery"]["sn"])
                TRACKER.reset_for_tag_override()
                if previous_uid and previous_uid != result["uid"]:
                    WRITE_QUEUE.remove(previous_uid)
                WRITE_QUEUE.remove(result["uid"])
                return self.reply(result)
            if path == "/api/battery/write":
                result = queue_record(lambda current: data.get("battery"),
                                      "Battery record write")
                return self.reply(result, 202 if result["queued"] else 200)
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

                result = queue_record(
                    lambda current: add_usage(current, int(device), extra, voltage, when),
                    "Manual usage write")
                return self.reply(result, 202 if result["queued"] else 200)
            if path == "/api/battery/status":
                note = int(data.get("n"))
                if note not in range(4):
                    raise ValueError("Battery status must be 0, 1, 2, or 3")

                result = queue_record(lambda current: {**current, "n": note},
                                      "Battery status write")
                return self.reply(result, 202 if result["queued"] else 200)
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
            return self.reply({"error": str(exc), **({"code": exc.code} if exc.code else {})}, exc.status)
        except TagSwappedError as exc:
            return self.reply({"error": str(exc), "code": "tag_swapped"}, 409)
        except BatteryTagFormatError as exc:
            return self.reply({"error": str(exc), "code": "invalid_battery_tag"}, 422)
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
    Thread(target=indicator_loop, name="reader-indicator", daemon=True).start()
    ThreadingHTTPServer(("", 7520), Handler).serve_forever()
