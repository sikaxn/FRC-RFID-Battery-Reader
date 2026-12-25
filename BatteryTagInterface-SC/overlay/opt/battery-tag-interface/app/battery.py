"""Battery record schema used by the original BatteryTagReader application."""
from __future__ import annotations
from datetime import datetime, timezone

MAX_USAGE = 14

def timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%y%m%d%H%M")

def normalize(value: dict | None) -> dict:
    source = value or {}
    result = {"sn": str(source.get("sn", "")), "fu": str(source.get("fu", "0000000000")), "cc": int(source.get("cc", 0)), "n": int(source.get("n", 0)), "u": []}
    if result["n"] not in range(4): raise ValueError("Note/status must be 0, 1, 2, or 3")
    for entry in source.get("u", []):
        if not isinstance(entry, dict): continue
        result["u"].append({"i": int(entry.get("i", 0)), "t": str(entry.get("t", "0000000000")), "d": int(entry.get("d", 0)), "e": int(entry.get("e", 0)), "v": entry.get("v", 0)})
    result["u"].sort(key=lambda x: x["i"])
    result["u"] = result["u"][-MAX_USAGE:]
    return result

def add_usage(record: dict, device: int, extra=0, voltage=0, when: str | None = None) -> dict:
    result = normalize(record)
    next_id = max((item["i"] for item in result["u"]), default=0) + 1
    result["u"].append({"i": next_id, "t": timestamp() if when is None else when, "d": int(device), "e": int(extra), "v": voltage})
    result["u"] = result["u"][-MAX_USAGE:]
    if int(device) == 2: result["cc"] += 1
    return result


def upsert_robot_usage(record: dict, session_id: int, when: str,
                       energy_kj: float, minimum_voltage: float | None) -> dict:
    """Update one robot session across disable cycles and service restarts."""
    result = normalize(record)
    if session_id < 1 or not any(item["i"] == session_id for item in result["u"]):
        if session_id <= max((item["i"] for item in result["u"]), default=0):
            raise ValueError("Session ID conflicts with a newer tag record")
        result["u"].append({"i": session_id, "t": when, "d": 1,
                            "e": round(energy_kj), "v": round(minimum_voltage or 0, 2)})
    else:
        item = next(item for item in result["u"] if item["i"] == session_id)
        if item["d"] != 1:
            raise ValueError("Session ID belongs to a non-robot record")
        item["t"] = when if when != "0000000000" else item["t"]
        item["e"] = max(int(item["e"]), round(energy_kj))
        voltage = round(minimum_voltage or 0, 2)
        if voltage > 0:
            item["v"] = min(float(item["v"]), voltage) if float(item["v"]) > 0 else voltage
    result["u"].sort(key=lambda item: item["i"])
    result["u"] = result["u"][-MAX_USAGE:]
    return result
