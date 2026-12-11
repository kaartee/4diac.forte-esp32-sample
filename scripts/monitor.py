#!/usr/bin/env python3
# Copyright (c) 2026 KT Elektronik GmbH
# SPDX-License-Identifier: EPL-2.0
"""
Cross-board serial console monitor for Zephyr applications.
Accepts either a positional <build_dir>, -d/--build-dir <build_dir>, or -p/--port <PORT>.
Auto-detects build directory, serial port (skipping FT2232 JTAG ports), and baud rate.
Supports Ctrl+R to reset target and Ctrl+C to exit.
"""

import argparse
import os
import sys
import threading
import time

from zephyr_board_utils import (
    detect_serial_port,
    wait_for_serial_port,
    find_app_build_dir,
    parse_config,
    release_port_lines,
    resolve_build_dir,
)

_WIN_EXT_KEY_MAP = {
    b"H": b"\x1b[A",   # Up
    b"P": b"\x1b[B",   # Down
    b"M": b"\x1b[C",   # Right
    b"K": b"\x1b[D",   # Left
    b"G": b"\x1b[H",   # Home
    b"O": b"\x1b[F",   # End
    b"S": b"\x1b[3~",  # Delete
}


def reset_target(ser, is_esp32: bool) -> None:
    if is_esp32:
        ser.dtr = False
        ser.rts = True
        time.sleep(0.05)
        ser.rts = False
    else:
        ser.dtr = False
        time.sleep(0.05)
        ser.dtr = True


def main() -> int:
    ap = argparse.ArgumentParser(description="Serial console monitor for Zephyr")
    ap.add_argument("build_dir", nargs="?", default=None, help="Build directory path")
    ap.add_argument("-d", "--build-dir", dest="build_dir_opt", default=None, help="Build directory path")
    ap.add_argument("-p", "--port", default=None, help="Serial port (auto-detected if omitted)")
    ap.add_argument("-b", "--baud", type=int, default=115200, help="Baud rate (default: 115200)")
    ap.add_argument("--no-reset", action="store_true", help="Do not reset target on connect")
    ap.add_argument("--no-esp32", action="store_true", help="Disable ESP32 DTR/RTS reset/line handling when -p is used without build_dir")
    args = ap.parse_args()

    explicit_build = args.build_dir_opt or args.build_dir
    build_dir = resolve_build_dir(explicit_build) if (explicit_build or not args.port) else None
    if build_dir is None and not args.port:
        return 1

    app_dir = find_app_build_dir(build_dir) if build_dir is not None else None
    if build_dir is not None and app_dir is None:
        print(f"Error: could not find Zephyr app build under {build_dir}", file=sys.stderr)
        return 1

    cfg = parse_config(app_dir) if app_dir is not None else {}
    if cfg:
        is_esp32 = cfg.get("CONFIG_SOC_FAMILY_ESPRESSIF_ESP32") == "y"
    else:
        is_esp32 = not args.no_esp32
    baud = args.baud

    port = args.port or wait_for_serial_port(cfg)
    if not port:
        print("Error: could not auto-detect serial port; pass -p <PORT>.", file=sys.stderr)
        return 1

    try:
        import serial
    except ImportError:
        print("Error: pyserial is required (pip install pyserial).", file=sys.stderr)
        return 1

    if is_esp32:
        release_port_lines(port)

    elf_info = f" (ELF: {app_dir / 'zephyr' / 'zephyr.elf'})" if app_dir is not None else ""
    print(f"Monitoring {port} @ {baud} baud{elf_info}")
    print("Press Ctrl+] or Ctrl+C to exit monitor (Ctrl+R to reset target).")

    ser = serial.Serial()
    ser.port = port
    ser.baudrate = baud
    ser.timeout = 0.05
    if is_esp32:
        ser.dtr = False
        ser.rts = False
    else:
        ser.dtr = True
    ser.open()

    stop_event = threading.Event()

    def reader() -> None:
        while not stop_event.is_set():
            try:
                data = ser.read(1024)
                if data:
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()
            except Exception:
                if not stop_event.is_set():
                    break

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    if not args.no_reset:
        reset_target(ser, is_esp32)

    try:
        if sys.platform == "win32":
            import msvcrt

            while True:
                if msvcrt.kbhit():
                    ch = msvcrt.getch()
                    if ch == b"\x1d":  # Ctrl+]
                        stop_event.set()
                        break
                    if ch and ch[0] == 29:
                        stop_event.set()
                        break
                    if ch == b"\x03":  # Ctrl+C
                        break
                    if ch == b"\x12":  # Ctrl+R
                        print("\n[Resetting target...]")
                        reset_target(ser, is_esp32)
                        continue
                    if ch in (b"\x00", b"\xe0") and msvcrt.kbhit():
                        ext = msvcrt.getch()
                        seq = _WIN_EXT_KEY_MAP.get(ext)
                        if seq:
                            ser.write(seq)
                        continue
                    ser.write(ch)
                else:
                    time.sleep(0.02)
        else:
            import select
            import termios
            import tty

            fd = sys.stdin.fileno()
            old_settings = termios.tcgetattr(fd)
            try:
                tty.setraw(fd)
                while True:
                    r, _, _ = select.select([fd], [], [], 0.05)
                    if r:
                        ch = os.read(fd, 1)
                        if ch and ch[0] == 29:
                            stop_event.set()
                            break
                        if ch == b"\x03":
                            break
                        if ch and ch[0] == 29:
                            stop_event.set()
                            break
                        if ch == b"\x12":
                            sys.stdout.write("\r\n[Resetting target...]\r\n")
                            sys.stdout.flush()
                            reset_target(ser, is_esp32)
                            continue
                        ser.write(ch)
            finally:
                termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        if is_esp32:
            try:
                ser.dtr = False
                ser.rts = False
            except Exception:
                pass
        ser.close()
        print("\nMonitor exited.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
