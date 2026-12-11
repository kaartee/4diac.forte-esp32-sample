#!/usr/bin/env python3
# Copyright (c) 2026 KT Elektronik GmbH
# SPDX-License-Identifier: EPL-2.0
"""Shared build-directory, Kconfig, and serial port helpers for flash.py and monitor.py."""

import os
import re
import sys
import time
from pathlib import Path

ESPRESSIF_VID = 0x303A
UART_BRIDGE_VIDS = {0x10C4, 0x1A86, 0x0403}
TEENSY_VID = 0x16C0
ZEPHYR_USB_VID = 0x2FE3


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


def find_app_build_dir(build_dir: Path) -> Path | None:
    for child in sorted(build_dir.iterdir()):
        if (
            child.is_dir()
            and child.name not in ("mcuboot", "_sysbuild")
            and (child / "zephyr" / ".config").is_file()
        ):
            return child
    if (build_dir / "zephyr" / ".config").is_file():
        return build_dir
    return None


def parse_config(app_dir: Path) -> dict[str, str]:
    cfg_path = app_dir / "zephyr" / ".config"
    if not cfg_path.is_file():
        return {}
    out: dict[str, str] = {}
    for line in cfg_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"^(CONFIG_[A-Z0-9_]+)=(.+)$", line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip('"')
    return out


def _com_num(dev: str) -> int:
    m = re.search(r"(\d+)$", dev)
    return int(m.group(1)) if m else 0


def _ftdi_channel_index(p) -> int:
    # Prefer USB interface index when available (e.g. Linux location "1-2:1.0" vs "1-2:1.1" or Windows MI_00/MI_01)
    for field in (getattr(p, "location", None), getattr(p, "hwid", None)):
        if not field:
            continue
        m = re.search(r"(?:MI_|:1\.|\.)(\d+)\b", str(field), re.IGNORECASE)
        if m:
            return int(m.group(1))
    return _com_num(p.device)


def release_port_lines(port: str | None) -> None:
    """De-assert DTR and RTS so USB-UART auto-reset circuits start from an idle state."""
    if not port:
        return
    try:
        import serial

        ser = serial.Serial()
        ser.port = port
        ser.baudrate = 115200
        ser.timeout = 0.05
        ser.dtr = False
        ser.rts = False
        ser.open()
        ser.close()
        time.sleep(0.15)
    except Exception:
        pass


def detect_serial_port(cfg: dict[str, str]) -> str | None:
    is_esp32 = cfg.get("CONFIG_SOC_FAMILY_ESPRESSIF_ESP32") == "y"
    if is_esp32 and os.environ.get("ESPTOOL_PORT"):
        return os.environ["ESPTOOL_PORT"]

    try:
        from serial.tools import list_ports
    except ImportError:
        return None

    ports = list(list_ports.comports())
    if not ports:
        return None

    # Dual-channel FT2232 (VID 0x0403, PID 0x6010, e.g. Espressif ESP-Prog / ESP32-Ethernet-Kit):
    # Channel A (index 0) is JTAG; Channel B (index 1) is UART + auto-reset.
    ft2232_groups: dict[str | None, list] = {}
    for p in ports:
        if p.vid == 0x0403 and p.pid == 0x6010:
            ft2232_groups.setdefault(p.serial_number, []).append(p)
    jtag_ports = set()
    for group in ft2232_groups.values():
        if len(group) >= 2:
            group.sort(key=_ftdi_channel_index)
            jtag_ports.add(group[0].device)

    ports = [p for p in ports if p.device not in jtag_ports]
    if not ports:
        return None

    if not is_esp32:
        expected_vids = {TEENSY_VID, ZEPHYR_USB_VID}
        cfg_vid = cfg.get("CONFIG_USBD_VID")
        if cfg_vid:
            try:
                expected_vids.add(int(cfg_vid, 0))
            except ValueError:
                pass
        matching = [p for p in ports if p.vid in expected_vids]
        if matching:
            return matching[0].device
        usb_ports = [p for p in ports if p.vid is not None]
        if len(usb_ports) == 1:
            return usb_ports[0].device
        return ports[0].device if len(ports) == 1 else None

    # Sort Espressif native USB first, then standard USB-UART bridges, then others
    def port_rank(p) -> tuple[int, int]:
        if p.vid == ESPRESSIF_VID:
            return (0, _com_num(p.device))
        if p.vid in UART_BRIDGE_VIDS:
            return (1, _com_num(p.device))
        return (2, _com_num(p.device))

    ports.sort(key=port_rank)
    if len(ports) == 1:
        return ports[0].device

    expected_soc = cfg.get("CONFIG_SOC", "esp32")
    expected_norm = expected_soc.lower().replace("-", "")
    is_native_usb_soc = expected_norm in (
        "esp32c3", "esp32c6", "esp32s2", "esp32s3", "esp32p4", "esp32h2",
    )

    preferred_rank = 0 if is_native_usb_soc else 1
    for rank in (preferred_rank, 1 - preferred_rank):
        candidates = [p for p in ports if port_rank(p)[0] == rank]
        if candidates:
            if len(candidates) > 1:
                print(
                    f"Multiple candidate ports for {expected_soc}: "
                    + ", ".join(f"{p.device} ({p.description})" for p in candidates)
                    + f"; selecting {candidates[0].device} (use -p to override)"
                )
            return candidates[0].device

    return None


def wait_for_serial_port(cfg: dict[str, str], timeout: float = 8.0) -> str | None:
    port = detect_serial_port(cfg)
    if port or timeout <= 0:
        return port
    deadline = time.monotonic() + timeout
    print("Waiting for target serial port to enumerate...", flush=True)
    while time.monotonic() < deadline:
        time.sleep(0.25)
        port = detect_serial_port(cfg)
        if port:
            return port
    return None
