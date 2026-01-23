import threading
import queue
import time
import tkinter as tk
from tkinter import scrolledtext

from smartcard.System import readers

COMMON_KEYS = [
    [0xFF] * 6,
    [0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5],
    [0xD3, 0xF7, 0xD3, 0xF7, 0xD3, 0xF7],
    [0x00] * 6,
]

NDEF_KEY = [0xD3, 0xF7, 0xD3, 0xF7, 0xD3, 0xF7]
KEY_A = 0x60
KEY_B = 0x61

BG_GREY = "#6e6e6e"
BG_YELLOW = "#e0b200"
BG_GREEN = "#2f9d57"
BG_RED = "#c7392f"


def pick_reader(prefer_name_contains=("ACS", "ACR122")):
    rlist = readers()
    if not rlist:
        raise Exception("No PC/SC readers found.")
    for r in rlist:
        if any(s in str(r) for s in prefer_name_contains):
            return r
    return rlist[0]


def is_reader_present(reader):
    try:
        return str(reader) in [str(r) for r in readers()]
    except Exception:
        return False


def apdu(conn, data):
    _, sw1, sw2 = conn.transmit(data)
    return (sw1, sw2)


def load_key(conn, key, slot=0x00):
    cmd = [0xFF, 0x82, 0x00, slot, 0x06] + key
    return apdu(conn, cmd) == (0x90, 0x00)


def auth_block(conn, block, key_type, key, slot=0x00):
    if not load_key(conn, key, slot):
        return False
    cmd = [0xFF, 0x86, 0x00, 0x00, 0x05, 0x01, 0x00, block, key_type, slot]
    return apdu(conn, cmd) == (0x90, 0x00)


def try_auth(conn, block):
    for key in COMMON_KEYS:
        if auth_block(conn, block, KEY_A, key):
            return (KEY_A, key)
    for key in COMMON_KEYS:
        if auth_block(conn, block, KEY_B, key):
            return (KEY_B, key)
    return (None, None)


def write_block(conn, block, buf16):
    if len(buf16) != 16:
        raise ValueError("Block must be 16 bytes")
    cmd = [0xFF, 0xD6, 0x00, block, 0x10] + buf16
    return apdu(conn, cmd) == (0x90, 0x00)


def trailer_block(sector):
    return sector * 4 + 3


def wipe_sector(conn, sector, log):
    tblock = trailer_block(sector)
    kt, key = try_auth(conn, tblock)
    if not kt:
        log(f"Cannot auth sector {sector}, skipping.")
        return False

    for i in range(3):
        blk = sector * 4 + i
        if blk == 0:
            continue
        if not auth_block(conn, blk, kt, key):
            log(f"Cannot auth block {blk}, skip wipe.")
            continue
        if not write_block(conn, blk, [0x00] * 16):
            log(f"Failed wipe block {blk}.")

    if not auth_block(conn, tblock, kt, key):
        log(f"Cannot auth trailer {tblock}, skip re-key.")
        return False
    trailer_bytes = NDEF_KEY + [0xFF, 0x07, 0x80, 0x69] + [0xFF] * 6
    if not write_block(conn, tblock, trailer_bytes):
        log(f"Failed to reset trailer {tblock}.")
        return False

    log(f"Sector {sector} wiped and re-keyed.")
    return True


def rebuild_mad(conn, log):
    blk1 = [0xD3, 0xF7, 0xD3, 0xF7, 0xD3, 0xF7, 0x03, 0xE1] + [0x00] * 8
    blk2 = [0x00] * 16
    for blk, data in [(1, blk1), (2, blk2)]:
        kt, key = try_auth(conn, blk)
        if not kt:
            log(f"Cannot auth MAD block {blk}, skipping.")
            continue
        if auth_block(conn, blk, kt, key):
            if write_block(conn, blk, data):
                log(f"Rewrote MAD block {blk}.")
            else:
                log(f"Failed to write MAD block {blk}.")


def write_ndef_ready(conn, log):
    text = "ready".encode("utf-8")
    ndef = [0xD1, 0x01, len(text) + 3, 0x54, 0x02, ord("e"), ord("n")] + list(text)
    tlv = [0x03, len(ndef)] + ndef + [0xFE]
    tlv_bytes = tlv + [0x00] * (48 - len(tlv))

    for i in range(3):
        blk = 4 + i
        kt, key = try_auth(conn, blk)
        if not kt:
            raise Exception(f"Auth failed block {blk}")
        if not auth_block(conn, blk, kt, key):
            raise Exception(f"Re-auth failed block {blk}")
        if not write_block(conn, blk, tlv_bytes[i * 16 : (i + 1) * 16]):
            raise Exception(f"Write failed block {blk}")
    log("Wrote NDEF TLV 'ready' into sector 1 blocks 4-6.")


class CardPrepApp:
    def __init__(self, root):
        self.root = root
        self.root.title("New Card Prep")
        self.root.geometry("720x520")
        self.root.configure(bg=BG_GREY)

        self.status_var = tk.StringVar(value="Place card on reader / 请将卡放到读卡器")
        self.status_label = tk.Label(
            root,
            textvariable=self.status_var,
            bg=BG_GREY,
            fg="white",
            font=("Segoe UI", 28, "bold"),
            pady=12,
        )
        self.status_label.pack(fill="x", padx=12, pady=(12, 6))

        self.console = scrolledtext.ScrolledText(
            root,
            height=6,
            wrap="word",
            bg="#111111",
            fg="#e0e0e0",
            font=("Consolas", 16),
        )
        self.console.pack(fill="both", expand=True, padx=12, pady=6)
        self.console.configure(state="disabled")

        self.button_row = tk.Frame(root, bg=BG_GREY)
        self.button_row.pack(pady=(6, 12))

        self.pause_button = tk.Button(
            self.button_row,
            text="Pause / 暂停",
            command=self.on_pause_continue,
            font=("Segoe UI", 12, "bold"),
            width=12,
        )
        self.pause_button.pack(side="left", padx=6)

        self.clear_button = tk.Button(
            self.button_row,
            text="Clear Console / 清空",
            command=self.clear_console,
            font=("Segoe UI", 12, "bold"),
            width=16,
        )
        self.clear_button.pack(side="left", padx=6)

        self.log_queue = queue.Queue()
        self.pause_event = threading.Event()
        self.pause_event.set()
        self.stop_event = threading.Event()
        self.worker = None
        self.state = "waiting"

        self.root.after(100, self.poll_log)
        self.worker = threading.Thread(target=self.monitor_loop, daemon=True)
        self.worker.start()

    def log(self, message):
        self.log_queue.put(message)

    def poll_log(self):
        while True:
            try:
                message = self.log_queue.get_nowait()
            except queue.Empty:
                break
            self.console.configure(state="normal")
            self.console.insert("end", message + "\n")
            self.console.see("end")
            self.console.configure(state="disabled")
        self.root.after(100, self.poll_log)

    def set_status(self, text, color):
        self.status_var.set(text)
        self.root.configure(bg=color)
        self.status_label.configure(bg=color)
        self.button_row.configure(bg=color)

    def set_status_threadsafe(self, text, color):
        self.root.after(0, lambda: self.set_status(text, color))

    def wait_if_paused(self):
        self.pause_event.wait()

    def on_pause_continue(self):
        if self.state == "running":
            return
        if self.state == "waiting":
            self.pause_event.clear()
            self.state = "paused"
            self.log("Paused / 已暂停.")
            self.pause_button.configure(text="Continue / 继续")
            return
        if self.state == "paused":
            self.pause_event.set()
            self.state = "waiting"
            self.log("Resumed / 已继续.")
            self.pause_button.configure(text="Pause / 暂停")

    def clear_console(self):
        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")

    def wait_for_card(self, reader):
        self.pause_button.configure(state="normal")
        self.set_status_threadsafe("Place card on reader / 请将卡放到读卡器", BG_GREY)
        self.log("Waiting for card... / 等待卡片...")
        conn = reader.createConnection()
        while not self.stop_event.is_set():
            self.wait_if_paused()
            try:
                conn.connect()
                return conn
            except Exception:
                if not is_reader_present(reader):
                    raise Exception("Reader disconnected.")
                time.sleep(0.6)
        return None

    def wait_for_removal(self, conn):
        self.pause_button.configure(state="normal")
        self.log("Waiting for card removal... / 等待移走卡片...")
        while not self.stop_event.is_set():
            try:
                conn.connect()
                time.sleep(0.6)
            except Exception:
                return

    def monitor_loop(self):
        while not self.stop_event.is_set():
            try:
                reader = pick_reader()
                self.log(f"Using reader: {reader}")
            except Exception as exc:
                self.log(f"Error / 错误: {exc}")
                self.set_status_threadsafe("Error / 错误", BG_RED)
                time.sleep(1.0)
                continue

            self.state = "waiting"
            try:
                conn = self.wait_for_card(reader)
            except Exception as exc:
                self.log(f"Error / 错误: {exc}")
                self.set_status_threadsafe("Error / 错误", BG_RED)
                time.sleep(1.0)
                continue
            if conn is None:
                break
            try:
                self.state = "running"
                self.pause_button.configure(state="disabled")
                self.set_status_threadsafe("Please wait / 请稍候", BG_YELLOW)
                self.log("Card detected. Starting wipe. / 检测到卡片，开始初始化。")
                for s in range(16):
                    self.wait_if_paused()
                    wipe_sector(conn, s, self.log)
                self.wait_if_paused()
                self.log("Rebuilding MAD. / 重建MAD。")
                rebuild_mad(conn, self.log)
                self.wait_if_paused()
                self.log("Writing initial NDEF message. / 写入初始NDEF。")
                write_ndef_ready(conn, self.log)
                self.wait_if_paused()
                self.log("Full wipe + re-init complete. / 完成。")
                self.set_status_threadsafe("Done - remove card / 完成 - 请移开卡片", BG_GREEN)
                self.state = "done"
            except Exception as exc:
                self.log(f"Error / 错误: {exc}")
                self.set_status_threadsafe("Error / 错误", BG_RED)
                self.state = "error"
            finally:
                self.pause_button.configure(state="normal")
                try:
                    conn.disconnect()
                except Exception:
                    pass
            self.wait_for_removal(conn)


def main():
    root = tk.Tk()
    app = CardPrepApp(root)
    app.set_status("Place card on reader / 请将卡放到读卡器", BG_GREY)
    root.mainloop()


if __name__ == "__main__":
    main()
