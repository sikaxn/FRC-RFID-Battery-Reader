#!/usr/bin/env python3
from __future__ import annotations
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse
from pcsc import Pcsc
from ndef import uid, read_user_area, write_user_area, unwrap_ndef_tlv, wrap_raw_ndef, text_record, parse_text_record, initialize_classic_1k
from battery import normalize, add_usage, timestamp

ROOT = Path(__file__).parent

def operation(fn):
    card = Pcsc().connect()
    try: return fn(card)
    finally: card.close()

def read_ndef(card):
    raw = read_user_area(card); msg = unwrap_ndef_tlv(raw)
    return {"uid": uid(card), "ndefHex": msg.hex().upper(), "text": parse_text_record(msg), "userAreaHex": raw.hex().upper()}

def read_battery(card):
    result = read_ndef(card)
    if result["text"] is None: raise ValueError("Tag contains NDEF but not a Text battery record")
    result["battery"] = normalize(json.loads(result["text"]))
    return result

def write_battery(card, record):
    record = normalize(record)
    write_user_area(card, wrap_raw_ndef(text_record(json.dumps(record, separators=(",", ":"), ensure_ascii=False))))
    return {"uid": uid(card), "battery": record}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args): print(fmt % args, flush=True)
    def reply(self, body, status=200):
        raw = json.dumps(body).encode()
        self.send_response(status); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
    def body(self):
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length) or b"{}")
    def do_GET(self):
        if urlparse(self.path).path == "/":
            raw = (ROOT / "app.html").read_bytes(); self.send_response(200); self.send_header("Content-Type", "text/html; charset=utf-8"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw); return
        try:
            if self.path == "/api/status":
                readers = Pcsc().readers()
                present, card_uid, error = False, None, None
                if readers:
                    try: card_uid = operation(uid); present = True
                    except Exception as exc: error = str(exc)
                return self.reply({"readers": readers, "cardPresent": present, "uid": card_uid, "error": error})
            if self.path == "/api/read":
                return self.reply(operation(read_ndef))
            if self.path == "/api/battery/read": return self.reply(operation(read_battery))
            self.reply({"error": "Not found"}, 404)
        except Exception as exc: self.reply({"error": str(exc)}, 400)
    def do_POST(self):
        try:
            data = self.body()
            if self.path == "/api/write-raw":
                value = "".join(data.get("hex", "").split())
                if len(value) % 2: raise ValueError("Hex must contain pairs of digits")
                msg = bytes.fromhex(value)
            elif self.path == "/api/write-text": msg = text_record(str(data.get("text", "")))
            elif self.path == "/api/battery/init":
                serial = str(data.get("sn", "")).strip()
                if not serial: raise ValueError("A serial number is required")
                def initialize(card):
                    initialize_classic_1k(card)
                    return write_battery(card, {"sn": serial, "fu": timestamp(), "cc": 0, "n": int(data.get("n", 0)), "u": []})
                return self.reply(operation(initialize))
            elif self.path == "/api/battery/write": return self.reply(operation(lambda card: write_battery(card, data.get("battery"))))
            elif self.path == "/api/battery/usage":
                device = data.get("device")
                device = {"robot": 1, "charger": 2}.get(str(device).lower(), device)
                if int(device) not in (1, 2): raise ValueError("Device must be robot or charger")
                def usage(card):
                    current = read_battery(card)["battery"]
                    return write_battery(card, add_usage(current, int(device), data.get("extra", 0), data.get("voltage", 0)))
                return self.reply(operation(usage))
            elif self.path == "/api/battery/status":
                def status(card):
                    current = read_battery(card)["battery"]
                    current["n"] = int(data.get("n"))
                    return write_battery(card, current)
                return self.reply(operation(status))
            else: return self.reply({"error": "Not found"}, 404)
            def write(card): write_user_area(card, wrap_raw_ndef(msg)); return {"uid": uid(card), "writtenBytes": len(msg)}
            return self.reply(operation(write))
        except ValueError as exc: self.reply({"error": str(exc)}, 400)
        except Exception as exc: self.reply({"error": str(exc)}, 400)

if __name__ == "__main__":
    ThreadingHTTPServer(("", 7520), Handler).serve_forever()
