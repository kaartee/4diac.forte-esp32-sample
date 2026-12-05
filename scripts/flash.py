#!/usr/bin/env python3
# Copyright (c) 2026 KT Elektronik GmbH
# SPDX-License-Identifier: EPL-2.0
"""
Flash Zephyr firmware (and LittleFS partition image if present) for any build directory.
Accepts either a positional <build_dir> or -d/--build-dir <build_dir>.
Auto-detects the target COM port on Espressif boards when -p/--port is omitted.
Passes --no-rebuild to west flash by default for fast flashing; pass --rebuild to rebuild first.
"""

import argparse
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from zephyr_board_utils import (
    detect_serial_port,
    find_app_build_dir,
    parse_config,
    resolve_build_dir,
)


def find_storage_offset(zephyr_dts: Path) -> str | None:
    if not zephyr_dts.is_file():
        return None
    text = zephyr_dts.read_text(encoding="utf-8", errors="ignore")

    partitions: list[tuple[str, str, str]] = []
    for m in re.finditer(
        r"(?:(?P<nodelabel>\w+)\s*:\s*)?partition@[0-9a-fA-F]+\s*\{(?P<body>[^{}]*)\}",
        text,
        re.DOTALL,
    ):
        nodelabel = m.group("nodelabel") or ""
        body = m.group("body")
        label_match = re.search(r'label\s*=\s*"([^"]+)"', body)
        part_label = label_match.group(1) if label_match else ""
        reg_match = re.search(r"reg\s*=\s*<\s*(0x[0-9a-fA-F]+|\d+)", body)
        if reg_match:
            partitions.append((nodelabel, part_label, reg_match.group(1)))

    # 1. Preferred: resolve the exact partition phandle referenced by zephyr,fstab,littlefs
    for m in re.finditer(
        r'\{([^{}]*compatible\s*=\s*"zephyr,fstab,littlefs"[^{}]*)\}',
        text,
        re.DOTALL,
    ):
        part_ref = re.search(r"partition\s*=\s*<&(\w+)>", m.group(1))
        if part_ref:
            target = part_ref.group(1)
            for nodelabel, _, offset in partitions:
                if nodelabel == target:
                    return offset

    # 2. Fallback: prefer explicit "lfs" partition over "storage" (which is NVS on Wi-Fi boards)
    for wanted in ("lfs_partition", "lfs", "storage_partition", "storage"):
        for nodelabel, part_label, offset in partitions:
            if nodelabel == wanted or part_label == wanted:
                return offset

    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Flash Zephyr firmware and LittleFS image")
    ap.add_argument("build_dir", nargs="?", default=None, help="Build directory path")
    ap.add_argument("-d", "--build-dir", dest="build_dir_opt", default=None, help="Build directory path")
    ap.add_argument("-p", "--port", default=None, help="Serial port (auto-detected if omitted)")
    ap.add_argument("--no-lfs", action="store_true", help="Skip flashing littlefs.bin")
    ap.add_argument("--rebuild", action="store_true", help="Allow west flash to rebuild before flashing")
    args, extra = ap.parse_known_args()

    build_dir = resolve_build_dir(args.build_dir_opt or args.build_dir)
    if build_dir is None:
        return 1

    app_dir = find_app_build_dir(build_dir)
    if app_dir is None:
        print(f"Error: could not find Zephyr app build under {build_dir}", file=sys.stderr)
        return 1

    cfg = parse_config(app_dir)
    is_esp32 = cfg.get("CONFIG_SOC_FAMILY_ESPRESSIF_ESP32") == "y"

    port = args.port
    if is_esp32 and not port:
        port = detect_serial_port(cfg)
        if port:
            print(f"Auto-detected {cfg.get('CONFIG_SOC', 'esp32')} on {port}")

    env = os.environ.copy()
    if is_esp32:
        env.setdefault("ESPTOOL_CONNECT_ATTEMPTS", "10")

    west_cmd = ["west", "flash", "-d", str(build_dir)]
    if not args.rebuild and "--no-rebuild" not in extra:
        west_cmd.append("--no-rebuild")
    west_cmd.extend(extra)
    if port and is_esp32 and "--esp-device" not in extra:
        west_cmd += ["--esp-device", port]
    elif not is_esp32 and not args.no_lfs and "--hex-file" not in extra:
        merged_hex = app_dir / "zephyr" / "zephyr_with_lfs.hex"
        if merged_hex.is_file():
            west_cmd += ["--hex-file", str(merged_hex)]

    rc = subprocess.call(west_cmd, env=env)
    if rc != 0:
        return rc

    lfs_bin = app_dir / "littlefs.bin"
    if is_esp32 and not args.no_lfs:
        if not lfs_bin.is_file():
            print(f"Note: {lfs_bin} not found; skipping LittleFS flash.")
            return 0
        offset = find_storage_offset(app_dir / "zephyr" / "zephyr.dts")
        if not offset:
            print(
                "Warning: could not find storage/lfs partition offset in zephyr.dts; skipping LittleFS flash.",
                file=sys.stderr,
            )
            return 0
        time.sleep(0.5)
        esptool_cmd = [sys.executable, "-m", "esptool"]
        if port:
            esptool_cmd += ["--port", port]
        esptool_cmd += ["--baud", "921600", "write-flash", offset, str(lfs_bin)]
        print(f"Flashing LittleFS image {lfs_bin} at {offset}...")
        return subprocess.call(esptool_cmd, env=env)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
