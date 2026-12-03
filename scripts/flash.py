#!/usr/bin/env python3
# Copyright (c) 2026 KT Elektronik GmbH
# SPDX-License-Identifier: EPL-2.0
"""
Flash Zephyr firmware (and LittleFS partition image if present) for any build directory.
Passes --no-rebuild to west flash by default for fast flashing; pass --rebuild to rebuild first.
"""

import argparse
import re
import subprocess
import sys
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


def find_storage_offset(zephyr_dts: Path) -> str | None:
    if not zephyr_dts.is_file():
        return None
    text = zephyr_dts.read_text(encoding="utf-8", errors="ignore")
    for m in re.finditer(
        r"(?:(?P<nodelabel>\w+)\s*:\s*)?partition@[0-9a-fA-F]+\s*\{(?P<body>[^}]*)\}",
        text,
        re.DOTALL,
    ):
        nodelabel = m.group("nodelabel") or ""
        body = m.group("body")
        label_match = re.search(r'label\s*=\s*"([^"]+)"', body)
        part_label = label_match.group(1) if label_match else ""
        if nodelabel in ("lfs_partition", "storage_partition") or part_label in ("storage", "lfs"):
            reg_match = re.search(r"reg\s*=\s*<\s*(0x[0-9a-fA-F]+|\d+)", body)
            if reg_match:
                return reg_match.group(1)
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="Flash Zephyr firmware and LittleFS image")
    ap.add_argument("build_dir", nargs="?", default=None, help="Build directory path")
    ap.add_argument("-p", "--port", default=None, help="Serial port (e.g. COM8)")
    ap.add_argument("--no-lfs", action="store_true", help="Skip flashing littlefs.bin")
    ap.add_argument("--rebuild", action="store_true", help="Allow west flash to rebuild before flashing")
    args, extra = ap.parse_known_args()

    build_dir = resolve_build_dir(args.build_dir)
    if build_dir is None:
        return 1

    app_dir = find_app_build_dir(build_dir)
    if app_dir is None:
        print(f"Error: could not find Zephyr app build under {build_dir}", file=sys.stderr)
        return 1

    cfg = (app_dir / "zephyr" / ".config").read_text(encoding="utf-8", errors="ignore")
    is_esp32 = "CONFIG_SOC_FAMILY_ESPRESSIF_ESP32=y" in cfg

    west_cmd = ["west", "flash", "-d", str(build_dir)]
    if not args.rebuild and "--no-rebuild" not in extra:
        west_cmd.append("--no-rebuild")
    west_cmd.extend(extra)
    if args.port and is_esp32 and "--esp-device" not in extra:
        west_cmd += ["--esp-device", args.port]

    rc = subprocess.call(west_cmd)
    if rc != 0:
        return rc

    lfs_bin = app_dir / "littlefs.bin"
    if is_esp32 and not args.no_lfs:
        if not lfs_bin.is_file():
            print(f"Note: {lfs_bin} not found; skipping LittleFS flash.")
            return 0
        offset = find_storage_offset(app_dir / "zephyr" / "zephyr.dts")
        if not offset:
            print("Warning: could not find storage/lfs partition offset in zephyr.dts; skipping LittleFS flash.", file=sys.stderr)
            return 0
        esptool_cmd = [sys.executable, "-m", "esptool"]
        if args.port:
            esptool_cmd += ["--port", args.port]
        esptool_cmd += ["--baud", "921600", "write-flash", offset, str(lfs_bin)]
        print(f"Flashing LittleFS image {lfs_bin} at {offset}...")
        return subprocess.call(esptool_cmd)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
