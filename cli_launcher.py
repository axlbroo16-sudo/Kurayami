"""Zero-bloat CLI & 1-click preset launcher for KurayamiRec v3.3.

Usage:
  python cli_launcher.py                                 # Interactive preset menu
  python cli_launcher.py --list                          # List available presets
  python cli_launcher.py --preset landscape_max_h264
  python cli_launcher.py --preset landscape_gdrive_zero_disk
  python cli_launcher.py --preset landscape_max_h264 --dry-run
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from recorder_core import (
    BASE_DIR,
    RecordingSession,
    build_scrcpy_command,
    config_from_preset,
    connect_dual_wireless,
    find_binary,
    list_adb_devices,
    load_presets,
    make_output_path,
)


def print_presets(data: dict) -> None:
    print("\nAvailable KurayamiRec Presets:")
    for key, p in data.get("presets", {}).items():
        res = "Native" if p.get("max_size", 0) == 0 else f"{p['max_size']}px"
        mode = "Headless" if p.get("headless") else "Preview"
        orient = p.get("capture_orientation", "auto")
        cloud = " -> GDrive" if p.get("gdrive_auto_move") else ""
        print(
            f"  - {key:<26} | {p.get('label', key)} "
            f"[{res}, {p.get('max_fps')}fps, {p.get('video_bitrate_mbps')}M "
            f"{p.get('video_codec', 'h264').upper()}, {orient}, {mode}{cloud}]"
        )


def pick_preset_interactive(data: dict) -> str:
    presets = list(data.get("presets", {}).items())
    if not presets:
        print("Error: No presets found in presets.json.")
        sys.exit(1)

    print("\n=== KurayamiRec v3.3 — Zero-Bloat Preset Launcher ===")
    for idx, (key, p) in enumerate(presets, start=1):
        res = "Native" if p.get("max_size", 0) == 0 else f"{p['max_size']}px"
        mode = "Headless (0% CPU)" if p.get("headless") else "Live Preview"
        cloud = " | Auto-Move -> GDrive" if p.get("gdrive_auto_move") else ""
        print(
            f"  [{idx}] {p.get('label', key)}\n"
            f"      {res} | {p.get('max_fps')}fps | {p.get('video_bitrate_mbps')} Mbps "
            f"{p.get('video_codec', 'h264').upper()} | {p.get('capture_orientation', 'auto')} | {mode}{cloud}"
        )

    choice = input(f"\nSelect preset [1-{len(presets)}] (Enter = 1): ").strip()
    if not choice:
        return presets[0][0]
    try:
        idx = int(choice) - 1
        if 0 <= idx < len(presets):
            return presets[idx][0]
    except ValueError:
        pass
    print("Invalid selection.")
    sys.exit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="KurayamiRec v3.3 Zero-Bloat CLI Launcher")
    parser.add_argument("--preset", help="Preset key from presets.json")
    parser.add_argument("--list", action="store_true", help="List presets and exit")
    parser.add_argument("--serial", default="", help="Specific ADB device serial")
    parser.add_argument("--out-dir", default="", help="Override output folder")
    parser.add_argument("--wireless", action="store_true", help="Auto-connect via saved 5 GHz router IP or hotspot gateway")
    parser.add_argument("--low-lag-record-only", action="store_true", help="Add --no-playback --no-control --video-buffer=0")
    parser.add_argument("--dry-run", action="store_true", help="Print scrcpy command and exit")
    args = parser.parse_args()

    data = load_presets()
    if args.list:
        print_presets(data)
        return 0

    preset_key = args.preset or pick_preset_interactive(data)
    presets = data.get("presets", {})
    if preset_key not in presets:
        print(f"Error: Preset '{preset_key}' not found.")
        print_presets(data)
        return 1

    cfg = config_from_preset(presets[preset_key], device_serial=args.serial)
    if args.low_lag_record_only:
        cfg.low_lag_record_only = True
    out_dir = Path(args.out_dir) if args.out_dir else (BASE_DIR / data.get("output_dir", "recordings"))
    if args.wireless and not args.dry_run:
        ok_w, target, mode, msg = connect_dual_wireless(data.get("saved_router_ip", ""))
        print(msg)
        if ok_w and target:
            cfg.device_serial = target
            cfg.connection_mode = mode
    elif cfg.device_serial and ":" in cfg.device_serial:
        cfg.connection_mode = "router"
    out_path = make_output_path(out_dir, cfg.container, mode=cfg.connection_mode)

    scrcpy_bin = find_binary("scrcpy") or "scrcpy"
    if args.dry_run:
        cmd = build_scrcpy_command(cfg, out_path, scrcpy_bin=scrcpy_bin)
        suffix = f" && rclone move -> {cfg.gdrive_remote}" if cfg.gdrive_auto_move else ""
        print("DRY RUN:", " ".join(cmd) + suffix)
        return 0

    if not find_binary("scrcpy"):
        print("ERROR: scrcpy.exe not found!")
        print("Download scrcpy-win64 from https://github.com/Genymobile/scrcpy/releases")
        print(f"and extract its files into: {BASE_DIR / 'scrcpy'}")
        return 1

    devices, err = list_adb_devices()
    if err:
        print(f"WARNING: {err}")
    elif not devices:
        print("ERROR: No USB Android phone detected. Plug in your phone and enable USB Debugging.")
        return 1
    else:
        ready = [d for d in devices if d.state == "device"]
        if not ready:
            print("ERROR: Phone detected but not authorized! Tap 'Allow USB debugging' on your phone.")
            for d in devices:
                print(f"  - {d.display_name}")
            return 1
        if not cfg.device_serial:
            cfg.device_serial = ready[0].serial
        print(f"Device ready: {ready[0].display_name}")

    print(f"\nRecording [{preset_key}] -> {out_path}")
    if cfg.gdrive_auto_move:
        print(f"Auto-Move enabled: will upload to {cfg.gdrive_remote} and delete local copy on stop.")
    print("Press Ctrl+C to stop cleanly and save.\n")

    done = False

    def _on_exit(rc: int, raw_path: Path, mp4_path, moved_to_cloud: bool):
        nonlocal done
        done = True
        print(f"\nFinished (exit code {rc}).")
        if moved_to_cloud:
            print(f"Uploaded to {cfg.gdrive_remote} (local file deleted).")
        else:
            print(f"Saved locally: {mp4_path or raw_path}")

    session = RecordingSession(
        config=cfg,
        output_path=out_path,
        scrcpy_bin=scrcpy_bin,
        on_log=lambda line: print(line),
        on_exit=_on_exit,
    )
    session.start()

    try:
        while not done:
            time.sleep(0.25)
    except KeyboardInterrupt:
        session.stop()
        while not done:
            time.sleep(0.1)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
