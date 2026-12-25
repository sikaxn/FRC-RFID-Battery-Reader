"""Single, prioritized light state for the ACR122U reader."""
from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from time import monotonic

import reader_feedback


@dataclass(frozen=True)
class LightState:
    code: str
    color: str
    mode: str
    reason: str

    def public(self) -> dict:
        return {"color": self.color, "mode": self.mode, "reason": self.reason}


def choose_light(*, reader_ready: bool, automatic: bool, tag_uid: str | None,
                 tag_error: str | None, tag_swapped: bool, battery_status: int | None,
                 writing: bool, write_failed: bool, queued: bool,
                 high_write_rate: bool, recovery_conflict: bool,
                 driver_mismatch: bool, robot_state_unknown: bool) -> LightState:
    if not reader_ready:
        return LightState("unavailable", "off", "off", "Reader unavailable")
    if writing:
        return LightState("writing", "amber", "solid", "Writing battery tag")
    if write_failed:
        return LightState("fault", "red", "flash", "Last tag write failed")
    if tag_error == "invalid":
        return LightState("fault", "red", "flash", "Tag needs initialization")
    if tag_error == "read_error":
        return LightState("fault", "red", "flash", "Tag read failed")
    if tag_swapped:
        return LightState("fault", "red", "flash", "Battery tag swapped since boot")
    if battery_status == 2:
        return LightState("fault", "red", "flash", "Battery tag is marked scrap")
    if driver_mismatch:
        return LightState("fault", "red", "flash", "Robot driver version mismatch")
    if robot_state_unknown:
        return LightState("fault", "red", "flash", "Robot enable state unavailable")
    if recovery_conflict:
        return LightState("attention", "amber", "flash", "Usage recovery needs review")
    if queued:
        return LightState("attention", "amber", "flash", "Tag write queued")
    if high_write_rate:
        return LightState("attention", "amber", "flash", "High tag write activity")
    if automatic and tag_uid is None:
        return LightState("attention", "amber", "flash", "Waiting for battery tag")
    if tag_uid is None:
        return LightState("idle", "red", "solid", "Reader ready for tag management; no tag")
    return LightState("ready", "green", "solid", "Battery tag ready")


class ReaderIndicator:
    # With no tag the ACR122U restores its own red LED during polling. Use
    # that red as the background of an attention pulse instead of refreshing
    # another color continuously. A tag-present light persists as commanded.
    AMBER_HALF_CYCLE = 0.65
    RED_HALF_CYCLE = 0.35

    def __init__(self):
        self._lock = Lock()
        self._state = LightState("unavailable", "off", "off", "Reader unavailable")
        self._reader = None
        self._tag_present = False
        self._applied_color = None
        self._phase_started_at = monotonic()
        self._preview_color = None
        self._preview_flash = False
        self._preview_until = 0.0

    def set_state(self, state: LightState, reader: str | None, tag_present: bool = False):
        with self._lock:
            if (reader != self._reader or state.code != self._state.code or
                    tag_present != self._tag_present):
                self._applied_color = None
                self._phase_started_at = monotonic()
            self._reader = reader
            self._state = state
            self._tag_present = tag_present

    def invalidate(self):
        with self._lock:
            self._applied_color = None

    def preview(self, color: str, flash: bool = False, seconds: float = 6.0):
        if color not in reader_feedback.COLORS or (flash and color not in ("amber", "red")):
            raise ValueError("Invalid reader light preview")
        with self._lock:
            self._preview_color = color
            self._preview_flash = flash
            self._preview_until = monotonic() + seconds
            self._phase_started_at = monotonic()
            self._applied_color = None

    def snapshot(self) -> dict:
        with self._lock:
            return self._state.public()

    def _target(self, now: float) -> str:
        if now < self._preview_until and self._preview_color is not None:
            color = self._preview_color
            flash = self._preview_flash
        else:
            color = self._state.color
            flash = self._state.mode == "flash"
        if not flash:
            return color
        half_cycle = self.RED_HALF_CYCLE if color == "red" else self.AMBER_HALF_CYCLE
        on_phase = int((now - self._phase_started_at) / half_cycle) % 2 == 0
        if not self._tag_present:
            return "amber" if on_phase else "red"
        return color if on_phase else "off"

    def due(self, now: float | None = None) -> bool:
        now = monotonic() if now is None else now
        with self._lock:
            if self._reader is None:
                return False
            return self._target(now) != self._applied_color

    def apply(self):
        """Caller holds NFC_LOCK; one short command never overlaps tag I/O."""
        now = monotonic()
        with self._lock:
            if self._reader is None:
                return
            color, reader = self._target(now), self._reader
            if color == self._applied_color:
                return
        reader_feedback.send([reader_feedback.led_command(color)], reader)
        with self._lock:
            self._applied_color = color
