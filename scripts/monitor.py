#!/usr/bin/env python3
# Copyright (c) 2026 KT Elektronik GmbH
# SPDX-License-Identifier: EPL-2.0
"""
Open the serial console monitor for any Zephyr build directory (sysbuild or single-image).
Auto-detects both the build directory (build or sole build*) and serial port unless specified,
and captures output from byte 0 across RTS reset without missing early boot messages.
"""

import argparse
import importlib.util
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path


def resolve_build_dir(arg: str | None) -> Path | None:
    if arg:
        p = Path(arg).resolve()
        if not p.is_dir():
            print(f"Error: build directory not found: {p}", file=sys.stderr)
            return None
        return p

    cwd = Path.cwd()
    if (cwd / "build").is_dir():
        return (cwd / "build").resolve()

    candidates = sorted(p for p in cwd.glob("build*") if p.is_dir())
    if len(candidates) == 1:
        return candidates[0].resolve()
    if len(candidates) > 1:
        print("Multiple build directories found; specify one:", file=sys.stderr)
        for c in candidates:
            print(f"  {c.name}", file=sys.stderr)
        return None

    print("Error: no build directory found; pass <build_dir>.", file=sys.stderr)
    return None


def find_zephyr_elf(build_dir: Path) -> Path | None:
    for child in sorted(build_dir.iterdir()):
        if child.is_dir() and child.name not in ("mcuboot", "_sysbuild"):
            candidate = child / "zephyr" / "zephyr.elf"
            if candidate.is_file():
                return candidate
    direct = build_dir / "zephyr" / "zephyr.elf"
    if direct.is_file():
        return direct
    return None


def detect_port(elf_path: Path) -> str | None:
    runners_yaml = elf_path.parent / "runners.yaml"
    if runners_yaml.is_file():
        text = runners_yaml.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"--(?:esp-device|port)[=\s]+([^\s'\"]+)", text)
        if m:
            return m.group(1)

    try:
        from serial.tools import list_ports

        ports = list(list_ports.comports())
        if len(ports) == 1:
            return ports[0].device
        if len(ports) > 1:
            usb_ports = [
                p.device for p in ports
                if any(
                    k in (p.description or "").upper()
                    for k in ("USB", "CP210", "CH340", "FTDI", "SERIAL", "CDC", "TEENSY")
                )
            ]
            if len(usb_ports) == 1:
                return usb_ports[0]
            print("Multiple serial ports detected; specify one with -p/--port:", file=sys.stderr)
            for p in ports:
                print(f"  {p.device}: {p.description}", file=sys.stderr)
    except Exception:
        pass
    return None


def detect_arch_and_prefix(elf_path: Path) -> tuple[bool, str]:
    config_file = elf_path.parent / ".config"
    if config_file.is_file():
        text = config_file.read_text(encoding="utf-8", errors="ignore")
        if "CONFIG_SOC_FAMILY_ESPRESSIF_ESP32=y" in text:
            if "CONFIG_RISCV=y" in text:
                return True, "riscv32-zephyr-elf-"
            return True, "xtensa-espressif_esp32_zephyr-elf-"
        if "CONFIG_ARM=y" in text:
            return False, "arm-zephyr-elf-"
    return False, ""


def find_esp_idf_monitor(build_dir: Path) -> tuple[bool, dict[str, str]]:
    env = os.environ.copy()
    if importlib.util.find_spec("esp_idf_monitor") is not None:
        return True, env
    for parent in [build_dir, *build_dir.parents]:
        candidate = parent / "modules" / "hal" / "espressif" / "tools" / "esp_idf_monitor"
        if (candidate / "esp_idf_monitor" / "__init__.py").is_file():
            existing = env.get("PYTHONPATH", "")
            env["PYTHONPATH"] = f"{candidate}{os.pathsep}{existing}" if existing else str(candidate)
            return True, env
    return False, env


def stream_serial(port: str, baud: int, do_reset: bool) -> int:
    import serial

    stop_event = threading.Event()
    ser = serial.Serial()
    ser.port = port
    ser.baudrate = baud
    ser.timeout = 0.05
    # Set control lines before open so opening the port doesn't glitch IO0/EN
    ser.dtr = False
    ser.rts = False
    ser.open()

    def reader() -> None:
        while not stop_event.is_set():
            try:
                waiting = ser.in_waiting
                data = ser.read(waiting if waiting > 0 else 1)
                if data:
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()
            except Exception:
                if not stop_event.is_set():
                    break

    t = threading.Thread(target=reader, daemon=True)
    t.start()

    if do_reset:
        ser.reset_input_buffer()
        ser.dtr = False
        ser.rts = True
        time.sleep(0.1)
        ser.rts = False

    print("Press Ctrl+C to exit monitor (Ctrl+R to reset target).", file=sys.stderr)
    try:
        if os.name == "nt":
            import msvcrt

            while True:
                if msvcrt.kbhit():
                    ch = msvcrt.getch()
                    if ch == b"\x03":  # Ctrl+C
                        break
                    if ch == b"\x12":  # Ctrl+R -> reset target
                        ser.dtr = False
                        ser.rts = True
                        time.sleep(0.1)
                        ser.rts = False
                        continue
                    ser.write(ch)
                else:
                    time.sleep(0.02)
        else:
            while True:
                time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        stop_event.set()
        ser.close()
        print("\nMonitor closed.", file=sys.stderr)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Open serial monitor for a Zephyr build")
    ap.add_argument(
        "build_dir",
        nargs="?",
        default=None,
        help="Build directory path (auto-detected if omitted)",
    )
    ap.add_argument(
        "-p", "--port",
        default=None,
        help="Serial port (auto-detected if omitted)",
    )
    ap.add_argument(
        "-b", "--baud",
        type=int,
        default=115200,
        help="Baud rate (default: 115200)",
    )
    ap.add_argument(
        "--no-reset",
        action="store_true",
        help="Do not reset Espressif target via RTS on connect",
    )
    args = ap.parse_args()

    build_dir = resolve_build_dir(args.build_dir)
    if build_dir is None:
        return 1

    elf_path = find_zephyr_elf(build_dir)
    if elf_path is None:
        print(f"Error: could not locate zephyr/zephyr.elf under {build_dir}", file=sys.stderr)
        return 1

    port = args.port or detect_port(elf_path)
    if not port:
        print("Error: could not auto-detect serial port; pass -p <port>.", file=sys.stderr)
        return 1

    is_esp32, prefix = detect_arch_and_prefix(elf_path)
    print(f"Monitoring {port} @ {args.baud} baud (ELF: {elf_path})")

    if is_esp32:
        has_idf_mon, env = find_esp_idf_monitor(build_dir)
        if has_idf_mon:
            cmd = [
                sys.executable, "-m", "esp_idf_monitor",
                "-p", port,
                "-b", str(args.baud),
            ]
            if prefix:
                cmd += ["--toolchain-prefix", prefix]
            cmd.append(str(elf_path))
            return subprocess.call(cmd, env=env)

    return stream_serial(port, args.baud, do_reset=(is_esp32 and not args.no_reset))


if __name__ == "__main__":
    raise SystemExit(main())
