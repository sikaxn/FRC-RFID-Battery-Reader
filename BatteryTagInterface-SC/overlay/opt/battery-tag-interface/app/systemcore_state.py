"""Read SystemCore state without initializing HAL or joining the robot app."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from urllib.request import urlopen
import json

ENABLE_NODE = Path("/dev/mrccan/enabledro")
TIME_URL = "http://127.0.0.1:4802/api/time"
TEAM_URL = "http://127.0.0.1:4800/api/team"
ROBOT_UNIT = "robot.service"


def enabled_status(path: Path = ENABLE_NODE) -> dict:
    try:
        with path.open("rb", buffering=0) as node:
            # The kernel device is seekable; pread matches scservices' reader.
            raw = os.pread(node.fileno(), 128, 0) if hasattr(os, "pread") else node.read(128)
        value = int(raw.strip(), 16)
    except (OSError, ValueError) as exc:
        return {"enabled": None, "error": str(exc)}
    return {"enabled": value != 0, "raw": f"{value:x}"}


def robot_service_status(unit: str = ROBOT_UNIT) -> dict:
    try:
        result = subprocess.run(
            ["systemctl", "show", unit, "--property=ActiveState,SubState,MainPID", "--no-pager"],
            capture_output=True, text=True, timeout=2, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"running": None, "error": str(exc)}
    values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
    state, substate = values.get("ActiveState"), values.get("SubState")
    if result.returncode != 0 or not state or not substate:
        return {"running": None, "error": result.stderr.strip() or "Robot service state unavailable"}
    try:
        pid = int(values.get("MainPID", "0"))
    except ValueError:
        pid = 0
    return {"running": state == "active" and substate == "running" and pid > 0,
            "state": state, "substate": substate, "pid": pid}


def clock_status(url: str = TIME_URL) -> dict:
    try:
        with urlopen(url, timeout=2) as response:
            data = json.load(response)
        if not isinstance(data, dict) or not isinstance(data.get("clock_valid"), bool):
            raise ValueError("SystemCore time response lacks clock_valid")
    except (OSError, ValueError, TypeError) as exc:
        return {"valid": None, "error": str(exc)}
    return {"valid": data["clock_valid"], "source": data.get("clock_source"),
            "ntpSynced": data.get("ntp_synced"), "epochMs": data.get("epoch_ms")}


def team_status(url: str = TEAM_URL) -> dict:
    try:
        with urlopen(url, timeout=2) as response:
            data = json.load(response)
        number = data.get("team_number") if isinstance(data, dict) else None
        if isinstance(number, bool) or not isinstance(number, int) or not 0 <= number <= 99999:
            raise ValueError("SystemCore team response lacks a valid team_number")
    except (OSError, ValueError, TypeError) as exc:
        return {"teamNumber": None, "error": str(exc)}
    return {"teamNumber": number}


def snapshot() -> dict:
    return {"robotEnabled": enabled_status(), "robotService": robot_service_status(),
            "clock": clock_status()}
