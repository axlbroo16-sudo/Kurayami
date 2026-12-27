"""Core USB/Wi-Fi phone screen-recording & LosslessCut-style visual editing engine for KurayamiRec v3.3.

Powered by ADB + scrcpy + FFmpeg/FFplay + optional rclone Google Drive auto-move.
Shared by gui_recorder.py (Tkinter desktop app / KurayamiRec.exe) and cli_launcher.py
(zero-bloat 1-click preset / terminal launcher). Uses only the Python 3 standard library.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

try:
    import winsound  # type: ignore
except ImportError:
    winsound = None  # type: ignore

# PyInstaller --onefile safe: points to the folder containing KurayamiRec.exe when frozen
if getattr(sys, "frozen", False):
    BASE_DIR = Path(sys.executable).resolve().parent
    RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", BASE_DIR)).resolve()
else:
    BASE_DIR = Path(__file__).resolve().parent
    RESOURCE_DIR = BASE_DIR


def find_asset(rel_path: str) -> Optional[Path]:
    """Locate a bundled icon/UI asset next to the EXE/script or inside PyInstaller _MEIPASS."""
    for root in (BASE_DIR, RESOURCE_DIR):
        candidate = root / rel_path
        if candidate.is_file():
            return candidate
    return None

PRESETS_FILE = BASE_DIR / "presets.json"

VALID_VIDEO_CODECS = ("h264", "h265", "av1")
VALID_AUDIO_CODECS = ("auto", "aac", "opus", "flac")
VALID_CONTAINERS = ("mkv", "mp4")
VALID_ORIENTATIONS = ("auto", "@270", "@90", "@0", "@180")
VALID_OPTIMIZATION_MODES = ("off", "low_lag_gaming", "ultra_light_upscale")
VALID_BITRATE_MODES = (0, 1, 2)  # 0=default, 1=VBR, 2=CBR
VALID_CONNECTION_MODES = ("usb", "router", "hotspot")
VALID_MIC_MODES = ("mix", "separate_tracks")
VALID_ROTATIONS = ("none", "90_cw", "90_ccw", "180")
VALID_CROP_ASPECTS = ("original", "16:9", "9:16", "1:1", "4:5")
VALID_COLOR_TONES = ("original", "vibrant", "warm_cinema", "cool_moody", "high_contrast", "bw")

GDRIVE_QUEUE_FILENAME = "gdrive_queue.json"


def play_beep(kind: str = "start") -> None:
    """Play a crisp Windows audio confirmation chime (safe no-op on non-Windows)."""
    if os.name != "nt" or winsound is None:
        return

    def _beep_worker() -> None:
        try:
            if kind == "start":
                winsound.Beep(980, 95)
                winsound.Beep(1320, 120)
            elif kind == "stop":
                winsound.Beep(880, 95)
                winsound.Beep(580, 130)
            elif kind == "clip":
                winsound.Beep(1240, 80)
                time.sleep(0.04)
                winsound.Beep(1480, 95)
            else:
                winsound.Beep(1000, 100)
        except Exception:
            pass

    threading.Thread(target=_beep_worker, daemon=True).start()


@dataclass
class RecordingConfig:
    label: str = "Custom"
    max_size: int = 0
    max_fps: int = 60
    video_bitrate_mbps: int = 16
    video_codec: str = "h264"
    video_encoder: str = ""
    bitrate_mode: int = 0  # 0=default, 1=VBR, 2=CBR
    i_frame_interval: int = 0
    capture_orientation: str = "@270"
    optimization_mode: str = "off"
    low_lag_record_only: bool = False
    upscale_720p_to_1080p: bool = False
    connection_mode: str = "usb"  # usb | router | hotspot
    container: str = "mkv"
    auto_remux_mp4: bool = True
    auto_reconnect: bool = True
    record_audio: bool = True
    audio_dup: bool = False
    audio_codec: str = "auto"
    audio_bitrate_kbps: int = 192
    record_mic: bool = False
    mic_device: str = ""
    mic_mode: str = "mix"
    replay_buffer_only: bool = False
    headless: bool = True
    turn_screen_off: bool = False
    stay_awake: bool = True
    gdrive_auto_move: bool = False
    gdrive_remote: str = "gdrive:KurayamiRec"
    device_serial: str = ""

    def validate(self) -> None:
        if self.max_size < 0:
            raise ValueError("max_size must be >= 0 (0 = native).")
        if not (1 <= self.max_fps <= 240):
            raise ValueError("max_fps must be between 1 and 240.")
        if not (1 <= self.video_bitrate_mbps <= 200):
            raise ValueError("video_bitrate_mbps must be between 1 and 200.")
        if self.video_codec not in VALID_VIDEO_CODECS:
            raise ValueError(f"Unsupported video_codec: {self.video_codec}")
        if self.bitrate_mode not in VALID_BITRATE_MODES:
            raise ValueError(f"Unsupported bitrate_mode: {self.bitrate_mode} (use 0, 1=VBR, or 2=CBR).")
        if not (0 <= self.i_frame_interval <= 30):
            raise ValueError("i_frame_interval must be between 0 and 30.")
        if self.capture_orientation not in VALID_ORIENTATIONS:
            raise ValueError(f"Unsupported capture_orientation: {self.capture_orientation}")
        if self.optimization_mode not in VALID_OPTIMIZATION_MODES:
            raise ValueError(f"Unsupported optimization_mode: {self.optimization_mode}")
        if self.connection_mode not in VALID_CONNECTION_MODES:
            raise ValueError(f"Unsupported connection_mode: {self.connection_mode}")
        if self.container not in VALID_CONTAINERS:
            raise ValueError(f"Unsupported container: {self.container}")
        if self.audio_codec not in VALID_AUDIO_CODECS:
            raise ValueError(f"Unsupported audio_codec: {self.audio_codec}")
        if not (32 <= self.audio_bitrate_kbps <= 512):
            raise ValueError("audio_bitrate_kbps must be between 32 and 512.")
        if self.mic_mode not in VALID_MIC_MODES:
            raise ValueError(f"Unsupported mic_mode: {self.mic_mode}")


@dataclass
class EncoderInfo:
    codec: str  # h264 | h265 | av1 | vp8 | ...
    name: str
    is_hw: bool
    is_vendor: bool = False
    is_alias: bool = False

    @property
    def display_label(self) -> str:
        kind = "HW" if self.is_hw else "SW"
        extra = " [alias]" if self.is_alias else (" [vendor]" if self.is_vendor else "")
        return f"{self.name} ({kind}, {self.codec.upper()}){extra}"


@dataclass
class AdbDevice:
    serial: str
    state: str
    model: str = "Android Device"

    @property
    def is_wifi(self) -> bool:
        return ":" in self.serial

    @property
    def display_name(self) -> str:
        conn = "Wi-Fi" if self.is_wifi else "USB"
        return f"{self.model} ({self.serial}) [{conn} - {self.state}]"


@dataclass
class MediaStream:
    map_spec: str  # e.g. "0:0", "0:1"
    stream_type: str  # "Video" | "Audio" | "Subtitle"
    codec: str
    summary: str


def find_binary(name: str, search_root: Path = BASE_DIR) -> Optional[str]:
    """Locate scrcpy, adb, ffmpeg, ffplay, or rclone in local portable folders first, then PATH."""
    exe_names = [f"{name}.exe", name] if os.name == "nt" else [name, f"{name}.exe"]
    local_dirs = [
        search_root / "scrcpy",
        search_root / "rclone",
        search_root / "bin",
        search_root,
    ]
    if search_root.exists():
        for child in sorted(search_root.iterdir()):
            if child.is_dir():
                low = child.name.lower()
                if low.startswith("scrcpy") or low.startswith("rclone"):
                    local_dirs.append(child)

    for folder in local_dirs:
        for exe in exe_names:
            candidate = folder / exe
            if candidate.is_file():
                return str(candidate)

    for exe in exe_names:
        found = shutil.which(exe)
        if found:
            return found
    return None


def create_desktop_shortcut(app_dir: Path = BASE_DIR, name: str = "KurayamiRec") -> Tuple[bool, str]:
    """Create a Windows Desktop shortcut (.lnk) pointing to KurayamiRec.exe (or Launch_GUI.bat)."""
    if os.name != "nt":
        return False, "Desktop shortcut creation is only supported on Windows."

    exe_target = app_dir / "KurayamiRec.exe"
    bat_target = app_dir / "Launch_GUI.bat"
    target = exe_target if exe_target.is_file() else bat_target
    if not target.is_file():
        return False, f"Launcher not found in {app_dir}"

    ico_target = app_dir / "assets" / "kurayamirec.ico"
    icon_line = ""
    if ico_target.is_file():
        icon_line = f"$sc.IconLocation = '{str(ico_target).replace(chr(39), chr(39)*2)},0'; "
    elif exe_target.is_file():
        icon_line = f"$sc.IconLocation = '{str(exe_target).replace(chr(39), chr(39)*2)},0'; "

    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) '{name}.lnk'; "
        "$sc = $ws.CreateShortcut($lnk); "
        f"$sc.TargetPath = '{str(target).replace(chr(39), chr(39)*2)}'; "
        f"$sc.WorkingDirectory = '{str(app_dir).replace(chr(39), chr(39)*2)}'; "
        f"{icon_line}"
        "$sc.Description = 'KurayamiRec — Android Screen & Audio Recorder'; "
        "$sc.Save(); "
        "Write-Output $lnk"
    )
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        creationflags=creationflags,
    )
    if proc.returncode == 0:
        return True, f"Desktop shortcut created: {proc.stdout.strip() or name + '.lnk'}"
    return False, f"Could not create shortcut: {proc.stderr.strip()[-200:]}"


def parse_adb_devices_output(raw_output: str) -> List[AdbDevice]:
    devices: List[AdbDevice] = []
    for line in raw_output.splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        serial, state = parts[0], parts[1]
        model = "Android Device"
        for token in parts[2:]:
            if token.startswith("model:"):
                model = token.split(":", 1)[1].replace("_", " ")
                break
        devices.append(AdbDevice(serial=serial, state=state, model=model))
    return devices


def parse_wifi_ip_from_adb(ip_output: str) -> Optional[str]:
    m = re.search(r"\bsrc\s+(\d{1,3}(?:\.\d{1,3}){3})\b", ip_output)
    if m and not m.group(1).startswith("127."):
        return m.group(1)
    m2 = re.search(r"\binet\s+(\d{1,3}(?:\.\d{1,3}){3})/\d+", ip_output)
    if m2 and not m2.group(1).startswith("127."):
        return m2.group(1)
    return None


def parse_default_gateways_from_ipconfig(raw_output: str) -> List[str]:
    """Extract IPv4 Default Gateways from Windows `ipconfig` output (preferring Wi-Fi adapter)."""
    wifi_gateways: List[str] = []
    other_gateways: List[str] = []
    in_wifi = False
    reading_gw = False
    ipv4_re = re.compile(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b")

    for raw_line in raw_output.splitlines():
        if not raw_line.strip():
            reading_gw = False
            continue
        # Adapter header lines are not indented and end with ":"
        if not raw_line[0].isspace() and raw_line.strip().endswith(":"):
            low = raw_line.lower()
            in_wifi = ("wireless lan adapter wi-fi" in low) or ("wi-fi" in low and "local area" not in low)
            reading_gw = False
            continue

        if "default gateway" in raw_line.lower():
            reading_gw = True
            after_colon = raw_line.split(":", 1)[1] if ":" in raw_line else ""
            m = ipv4_re.search(after_colon)
            if m and m.group(1) not in ("0.0.0.0", "127.0.0.1"):
                target = wifi_gateways if in_wifi else other_gateways
                if m.group(1) not in target:
                    target.append(m.group(1))
            continue

        if reading_gw:
            # Continuation line for dual-stack gateways (IPv6 on line 1, IPv4 on line 2)
            if ":" in raw_line and "." not in raw_line:
                # Could be an IPv6 continuation or next labeled field
                if re.search(r"[a-zA-Z]{3,}\s*.*:", raw_line):
                    reading_gw = False
                continue
            if re.search(r"[a-zA-Z]{3,}.*:", raw_line):
                reading_gw = False
                continue
            m = ipv4_re.search(raw_line)
            if m and m.group(1) not in ("0.0.0.0", "127.0.0.1"):
                target = wifi_gateways if in_wifi else other_gateways
                if m.group(1) not in target:
                    target.append(m.group(1))
                reading_gw = False

    ordered = list(wifi_gateways)
    for gw in other_gateways:
        if gw not in ordered:
            ordered.append(gw)
    return ordered


def detect_hotspot_gateway_ip() -> Optional[str]:
    """Detect phone's 5 GHz hotspot Default Gateway IPv4 silently via `ipconfig`."""
    if os.name != "nt":
        return None
    try:
        proc = subprocess.run(
            ["ipconfig"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        gateways = parse_default_gateways_from_ipconfig(proc.stdout)
        return gateways[0] if gateways else None
    except Exception:
        return None


def _normalize_adb_target(ip_or_target: str, port: int = 5555) -> str:
    s = (ip_or_target or "").strip()
    if not s:
        return ""
    if ":" in s:
        return s
    return f"{s}:{port}"


def disconnect_wireless_adb(adb_bin: Optional[str] = None) -> Tuple[bool, str]:
    """Disconnect all wireless ADB TCP/IP targets silently."""
    adb_path = adb_bin or find_binary("adb")
    if not adb_path:
        return False, "adb.exe not found."
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            [adb_path, "disconnect"],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=creationflags,
        )
        out = (proc.stdout or proc.stderr or "Disconnected wireless ADB.").strip()
        return proc.returncode == 0, out
    except Exception as exc:
        return False, f"Disconnect error: {exc}"


def connect_single_wireless(
    ip_or_target: str,
    mode: str = "router",
    port: int = 5555,
    adb_bin: Optional[str] = None,
    timeout_sec: float = 5.0,
) -> Tuple[bool, Optional[str], str, str]:
    """Connect to a single wireless ADB target silently (CREATE_NO_WINDOW)."""
    adb_path = adb_bin or find_binary("adb")
    if not adb_path:
        return False, None, "", "adb.exe not found."
    target = _normalize_adb_target(ip_or_target, port)
    if not target:
        return False, None, "", "No IP address provided."
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    label = "Wi-Fi Router" if mode == "router" else "5 GHz Hotspot"
    try:
        proc = subprocess.run(
            [adb_path, "connect", target],
            capture_output=True,
            text=True,
            timeout=timeout_sec,
            creationflags=creationflags,
        )
        out = (proc.stdout + " " + proc.stderr).strip()
        low = out.lower()
        if "connected to" in low or "already connected" in low:
            return True, target, mode, f"Connected via {label} ({target})"
        return False, None, "", f"{label} ({target}): {out or 'failed'}"
    except subprocess.TimeoutExpired:
        return False, None, "", f"{label} ({target}): timed out"
    except Exception as exc:
        return False, None, "", f"{label} ({target}): {exc}"


def parse_mdns_adb_targets(raw_output: str) -> List[str]:
    """Parse `adb mdns services` output for wireless ADB host:port targets."""
    targets: List[str] = []
    for line in raw_output.splitlines():
        m = re.search(r"(\d{1,3}(?:\.\d{1,3}){3}:\d{2,5})\b", line)
        if m:
            t = m.group(1)
            if not t.startswith("127.") and t not in targets:
                targets.append(t)
    return targets


def discover_mdns_adb_targets(adb_bin: Optional[str] = None) -> List[str]:
    """Discover Android devices advertising Wireless Debugging / ADB via mDNS."""
    adb_path = adb_bin or find_binary("adb")
    if not adb_path:
        return []
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            [adb_path, "mdns", "services"],
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=creationflags,
        )
        return parse_mdns_adb_targets((proc.stdout or "") + "\n" + (proc.stderr or ""))
    except Exception:
        return []


def detect_local_wifi_ipv4() -> Optional[str]:
    """Detect this PC's Wi-Fi IPv4 address via `ipconfig`."""
    if os.name != "nt":
        return None
    try:
        proc = subprocess.run(
            ["ipconfig"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        in_wifi = False
        for raw_line in proc.stdout.splitlines():
            if not raw_line.strip():
                continue
            if not raw_line[0].isspace() and raw_line.strip().endswith(":"):
                low = raw_line.lower()
                in_wifi = ("wireless lan adapter wi-fi" in low) or ("wi-fi" in low and "local area" not in low)
                continue
            if in_wifi and "ipv4 address" in raw_line.lower():
                m = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", raw_line)
                if m and not m.group(1).startswith("127."):
                    return m.group(1)
    except Exception:
        pass
    return None


def scan_subnet_for_adb(
    local_ip: Optional[str] = None,
    port: int = 5555,
    timeout_sec: float = 0.25,
    exclude_ips: Optional[List[str]] = None,
) -> List[str]:
    """Quick parallel /24 TCP scan for Android devices listening on ADB port 5555."""
    pc_ip = local_ip or detect_local_wifi_ipv4()
    if not pc_ip:
        return []
    parts = pc_ip.split(".")
    if len(parts) != 4:
        return []
    prefix = ".".join(parts[:3])
    skip = {pc_ip, f"{prefix}.0", f"{prefix}.255"}
    if exclude_ips:
        skip.update(exclude_ips)

    def _probe(ip: str) -> Optional[str]:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(timeout_sec)
                if sock.connect_ex((ip, port)) == 0:
                    return f"{ip}:{port}"
        except OSError:
            pass
        return None

    candidates = [f"{prefix}.{i}" for i in range(1, 255) if f"{prefix}.{i}" not in skip]
    found: List[str] = []
    with ThreadPoolExecutor(max_workers=48) as ex:
        futures = [ex.submit(_probe, ip) for ip in candidates]
        for fut in as_completed(futures):
            res = fut.result()
            if res:
                found.append(res)
    return found


def connect_dual_wireless(
    saved_router_ip: str = "",
    port: int = 5555,
    adb_bin: Optional[str] = None,
    timeout_sec: float = 5.0,
    auto_scan: bool = True,
) -> Tuple[bool, Optional[str], str, str]:
    """Automatic zero-config wireless ADB connector (runs silently with CREATE_NO_WINDOW).

    Tries in order:
      1. Saved/last-known phone IP (fast path)
      2. mDNS auto-discovery (`adb mdns services`)
      3. Phone's 5 GHz hotspot Default Gateway via `ipconfig`
      4. Fast local /24 subnet scan on port 5555 (handles DHCP IP changes automatically)
    Returns: (ok, target_serial_or_None, mode ("router"|"hotspot"|""), message)
    """
    adb_path = adb_bin or find_binary("adb")
    if not adb_path:
        return False, None, "", "adb.exe not found."

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    tried: set = set()
    errors: List[str] = []

    def _try_target(mode: str, target: str) -> Tuple[bool, Optional[str], str, str]:
        if target in tried:
            return False, None, "", ""
        tried.add(target)
        try:
            proc = subprocess.run(
                [adb_path, "connect", target],
                capture_output=True,
                text=True,
                timeout=timeout_sec,
                creationflags=creationflags,
            )
            out = (proc.stdout + " " + proc.stderr).strip()
            low = out.lower()
            if "connected to" in low or "already connected" in low:
                label = "Wi-Fi Router" if mode == "router" else "5 GHz Hotspot"
                return True, target, mode, f"Connected via {label} ({target})"
            errors.append(f"{mode}={target}: {out or 'failed'}")
        except subprocess.TimeoutExpired:
            errors.append(f"{mode}={target}: timed out")
        except Exception as exc:
            errors.append(f"{mode}={target}: {exc}")
        return False, None, "", ""

    # 1. Saved / last-known phone IP
    router_target = _normalize_adb_target(saved_router_ip, port)
    if router_target:
        res = _try_target("router", router_target)
        if res[0]:
            return res

    # 2. Automatic mDNS discovery (Android 11+ / Wireless Debugging)
    for mdns_target in discover_mdns_adb_targets(adb_bin=adb_path):
        res = _try_target("router", mdns_target)
        if res[0]:
            return res

    # 3. 5 GHz Hotspot Default Gateway via ipconfig
    gw_ip = detect_hotspot_gateway_ip()
    if gw_ip:
        gw_target = _normalize_adb_target(gw_ip, port)
        res = _try_target("hotspot", gw_target)
        if res[0]:
            return res

    # 4. Fast automatic subnet scan on port 5555 (handles DHCP IP changes with zero user input)
    if auto_scan:
        exclude = [gw_ip] if gw_ip else []
        for found_target in scan_subnet_for_adb(port=port, exclude_ips=exclude):
            res = _try_target("router", found_target)
            if res[0]:
                return res

    if not errors:
        return (
            False,
            None,
            "",
            "No wireless phone found automatically. Plug in USB once and click Auto Connect Wireless.",
        )
    return (
        False,
        None,
        "",
        "Could not find phone wirelessly (" + "; ".join(errors[-3:]) + "). Plug in USB once to enable Wireless.",
    )


def parse_scrcpy_encoders(raw_output: str) -> List[EncoderInfo]:
    """Parse `scrcpy --list-encoders` output into EncoderInfo entries."""
    encoders: List[EncoderInfo] = []
    pattern = re.compile(
        r"--video-codec=(\S+)\s+--video-encoder=(\S+)\s+\((hw|sw)\)(.*)",
        re.IGNORECASE,
    )
    for line in raw_output.splitlines():
        m = pattern.search(line)
        if not m:
            continue
        codec = m.group(1).lower()
        name = m.group(2)
        is_hw = m.group(3).lower() == "hw"
        tail = m.group(4).lower()
        encoders.append(
            EncoderInfo(
                codec=codec,
                name=name,
                is_hw=is_hw,
                is_vendor="[vendor]" in tail,
                is_alias="(alias" in tail,
            )
        )
    return encoders


def pick_best_hw_encoder(encoders: List[EncoderInfo], codec: str = "h264") -> Optional[str]:
    """Choose the best hardware encoder for a codec (prefers non-alias vendor HW encoder)."""
    target = codec.lower()
    hw = [e for e in encoders if e.codec == target and e.is_hw]
    if not hw:
        return None
    hw.sort(key=lambda e: (e.is_alias, not e.is_vendor, e.name))
    return hw[0].name


def list_scrcpy_encoders(
    serial: str = "", scrcpy_bin: Optional[str] = None
) -> Tuple[List[EncoderInfo], Optional[str]]:
    """Run `scrcpy --list-encoders` silently once and parse hardware/software encoders."""
    scrcpy_path = scrcpy_bin or find_binary("scrcpy")
    if not scrcpy_path:
        return [], "scrcpy.exe not found."
    cmd = [scrcpy_path]
    if serial:
        cmd.extend(["-s", serial])
    cmd.append("--list-encoders")
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=12,
            creationflags=creationflags,
        )
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        encoders = parse_scrcpy_encoders(combined)
        if encoders:
            return encoders, None
        return [], combined.strip()[-200:] or "No video encoders reported by scrcpy."
    except Exception as exc:
        return [], f"Encoder scan error: {exc}"


def parse_battery_dumpsys(raw_output: str) -> Tuple[Optional[int], Optional[float]]:
    level: Optional[int] = None
    temp_c: Optional[float] = None
    m_lvl = re.search(r"^\s*level:\s*(\d+)\s*$", raw_output, re.MULTILINE)
    if m_lvl:
        level = int(m_lvl.group(1))
    m_tmp = re.search(r"^\s*temperature:\s*(\d+)\s*$", raw_output, re.MULTILINE)
    if m_tmp:
        temp_c = round(int(m_tmp.group(1)) / 10.0, 1)
    return level, temp_c


def get_phone_battery_info(
    serial: str = "", adb_bin: Optional[str] = None
) -> Tuple[Optional[int], Optional[float]]:
    adb_path = adb_bin or find_binary("adb")
    if not adb_path:
        return None, None
    cmd = [adb_path]
    if serial:
        cmd.extend(["-s", serial])
    cmd.extend(["shell", "dumpsys", "battery"])
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=creationflags,
        )
        if proc.returncode != 0:
            return None, None
        return parse_battery_dumpsys(proc.stdout)
    except Exception:
        return None, None


def list_adb_devices(adb_bin: Optional[str] = None) -> Tuple[List[AdbDevice], Optional[str]]:
    adb_path = adb_bin or find_binary("adb")
    if not adb_path:
        return [], "adb.exe not found. Drop scrcpy-win64 into the ./scrcpy/ folder."
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            [adb_path, "devices", "-l"],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=creationflags,
        )
        return parse_adb_devices_output(proc.stdout), None
    except Exception as exc:
        return [], f"ADB error: {exc}"


def switch_device_to_wifi(
    serial: str = "", port: int = 5555, adb_bin: Optional[str] = None
) -> Tuple[bool, Optional[str], str]:
    adb_path = adb_bin or find_binary("adb")
    if not adb_path:
        return False, None, "adb.exe not found."

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    prefix = [adb_path, "-s", serial] if serial else [adb_path]

    try:
        p_ip = subprocess.run(
            prefix + ["shell", "ip", "route"],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=creationflags,
        )
        ip = parse_wifi_ip_from_adb(p_ip.stdout)
        if not ip:
            p_ip2 = subprocess.run(
                prefix + ["shell", "ip", "-f", "inet", "addr", "show", "wlan0"],
                capture_output=True,
                text=True,
                timeout=6,
                creationflags=creationflags,
            )
            ip = parse_wifi_ip_from_adb(p_ip2.stdout)
        if not ip:
            return (
                False,
                None,
                "Could not find phone Wi-Fi IP. Make sure phone & laptop are on the same Wi-Fi.",
            )

        subprocess.run(
            prefix + ["tcpip", str(port)],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=creationflags,
        )
        time.sleep(1.3)

        target = f"{ip}:{port}"
        p_conn = subprocess.run(
            [adb_path, "connect", target],
            capture_output=True,
            text=True,
            timeout=8,
            creationflags=creationflags,
        )
        out = (p_conn.stdout + " " + p_conn.stderr).strip()
        if "connected to" in out.lower() or "already connected" in out.lower():
            return (
                True,
                target,
                f"Wireless ADB ready at {target} — you can unplug the USB cable now!",
            )
        return False, None, f"Wi-Fi connect failed ({target}): {out}"
    except Exception as exc:
        return False, None, f"Wi-Fi switch error: {exc}"


def parse_dshow_audio_devices(ffmpeg_stderr: str) -> List[str]:
    mics: List[str] = []
    in_audio_section = False
    for raw_line in ffmpeg_stderr.splitlines():
        line = raw_line.strip()
        low = line.lower()
        if "directshow video devices" in low:
            in_audio_section = False
            continue
        if "directshow audio devices" in low:
            in_audio_section = True
            continue
        if "alternative name" in low:
            continue
        m_modern = re.search(r'"([^"]+)"\s*\(audio\)', line)
        if m_modern:
            name = m_modern.group(1)
            if name not in mics:
                mics.append(name)
            continue
        if in_audio_section:
            m_leg = re.search(r'"([^"]+)"', line)
            if m_leg:
                name = m_leg.group(1)
                if name not in mics:
                    mics.append(name)
    return mics


def list_windows_mics(ffmpeg_bin: Optional[str] = None) -> Tuple[List[str], Optional[str]]:
    if os.name != "nt":
        return [], "DirectShow microphone listing is only available on Windows."
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return [], "FFmpeg not found; install FFmpeg to record laptop microphone."
    try:
        proc = subprocess.run(
            [ffmpeg_path, "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        mics = parse_dshow_audio_devices(proc.stderr)
        return mics, None if mics else "No Windows microphone detected."
    except Exception as exc:
        return [], f"Mic scan error: {exc}"


def load_presets(path: Path = PRESETS_FILE) -> Dict:
    if not path.is_file():
        return {"output_dir": "recordings", "default_preset": "landscape_low_lag", "presets": {}}
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def save_presets(data: Dict, path: Path = PRESETS_FILE) -> None:
    tmp = path.with_suffix(".json.tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    tmp.replace(path)


def config_from_preset(preset_dict: Dict, device_serial: str = "") -> RecordingConfig:
    allowed = {f.name for f in RecordingConfig.__dataclass_fields__.values()}
    filtered = {k: v for k, v in preset_dict.items() if k in allowed}
    filtered["device_serial"] = device_serial
    cfg = RecordingConfig(**filtered)
    cfg.validate()
    return cfg


def make_output_path(
    output_dir: Path, container: str, prefix: str = "", mode: str = ""
) -> Path:
    """Create a clean auto-named output path (e.g. 2026-12-22_08-30-15_hotspot.mkv)."""
    output_dir.mkdir(parents=True, exist_ok=True)
    if mode:
        safe_mode = re.sub(r"[^a-z0-9_-]+", "_", mode.strip().lower()).strip("_") or "usb"
        stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        return output_dir / f"{stamp}_{safe_mode}.{container}"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    tag = prefix or "kurayami_rec"
    return output_dir / f"{tag}_{stamp}.{container}"


def build_scrcpy_command(
    config: RecordingConfig,
    output_path: Path,
    scrcpy_bin: str = "scrcpy",
) -> List[str]:
    config.validate()
    cmd: List[str] = [scrcpy_bin]

    if config.device_serial:
        cmd.extend(["-s", config.device_serial])

    cmd.append(f"--record={output_path}")

    opt = config.optimization_mode
    is_opt = opt in ("low_lag_gaming", "ultra_light_upscale")

    vcodec = "h264" if is_opt else config.video_codec
    cmd.append(f"--video-bit-rate={config.video_bitrate_mbps}M")
    cmd.append(f"--max-fps={config.max_fps}")
    cmd.append(f"--video-codec={vcodec}")

    if config.video_encoder:
        cmd.append(f"--video-encoder={config.video_encoder}")

    codec_opts: List[str] = []
    if is_opt:
        codec_opts.append("priority=0")
    else:
        if config.i_frame_interval > 0:
            codec_opts.append(f"i-frame-interval={config.i_frame_interval}")
        if config.bitrate_mode in (1, 2):
            codec_opts.append(f"bitrate-mode={config.bitrate_mode}")
    if codec_opts:
        cmd.append(f"--video-codec-options={','.join(codec_opts)}")

    if config.capture_orientation and config.capture_orientation != "auto":
        cmd.append(f"--capture-orientation={config.capture_orientation}")

    effective_max_size = config.max_size
    if opt == "ultra_light_upscale" and (effective_max_size == 0 or effective_max_size > 1600):
        effective_max_size = 1600
    if effective_max_size > 0:
        cmd.append(f"--max-size={effective_max_size}")

    if config.low_lag_record_only:
        cmd.append("--no-window")
        cmd.append("--no-playback")
        cmd.append("--no-control")
        cmd.append("--video-buffer=0")
    elif config.headless:
        cmd.append("--no-window")
        if not (is_opt and config.record_audio):
            cmd.append("--no-playback")
    else:
        if config.turn_screen_off:
            cmd.append("--turn-screen-off")

    if config.stay_awake and not config.headless and not config.low_lag_record_only:
        cmd.append("--stay-awake")

    if not config.record_audio:
        cmd.append("--no-audio")
    else:
        if config.audio_dup:
            cmd.append("--audio-source=playback")
        # "auto" uses scrcpy's native opus capture; remux_mkv_to_mp4 converts to AAC 192k for MP4 compatibility.
        effective_acodec = "opus" if config.audio_codec == "auto" else config.audio_codec
        cmd.append(f"--audio-codec={effective_acodec}")
        if effective_acodec != "flac":
            cmd.append(f"--audio-bit-rate={config.audio_bitrate_kbps}K")
        if config.audio_dup:
            cmd.append("--audio-dup")
        elif is_opt and not config.headless:
            cmd.append("--audio-buffer=40")

    return cmd


def build_highlight_ffmpeg_command(
    source_path: Path,
    seconds: int,
    output_mp4: Path,
    ffmpeg_bin: str = "ffmpeg",
) -> List[str]:
    sec = max(5, min(int(seconds), 600))
    return [
        ffmpeg_bin,
        "-y",
        "-sseof",
        f"-{sec}",
        "-i",
        str(source_path),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(output_mp4),
    ]


def save_highlight_clip(
    source_path: Path,
    seconds: int,
    output_dir: Path,
    ffmpeg_bin: Optional[str] = None,
) -> Tuple[Optional[Path], str]:
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return None, "FFmpeg not found; cannot extract highlight clip."
    if not source_path.is_file() or source_path.stat().st_size == 0:
        return None, "Active recording file not ready yet; wait a few seconds and try again."

    hl_dir = output_dir / "highlights"
    hl_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_mp4 = hl_dir / f"highlight_{seconds}s_{stamp}.mp4"
    cmd = build_highlight_ffmpeg_command(source_path, seconds, out_mp4, ffmpeg_path)
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=creationflags)
    if proc.returncode == 0 and out_mp4.is_file() and out_mp4.stat().st_size > 0:
        mb = out_mp4.stat().st_size / (1024 * 1024)
        return out_mp4, f"Saved {seconds}s highlight: highlights/{out_mp4.name} ({mb:.1f} MB)"
    return None, f"Highlight clip failed: {proc.stderr.strip()[-200:]}"


def build_mic_merge_command(
    video_path: Path,
    mic_path: Path,
    output_mp4: Path,
    mic_mode: str = "mix",
    ffmpeg_bin: str = "ffmpeg",
) -> List[str]:
    if mic_mode == "separate_tracks":
        return [
            ffmpeg_bin,
            "-y",
            "-i",
            str(video_path),
            "-i",
            str(mic_path),
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-shortest",
            "-movflags",
            "+faststart",
            str(output_mp4),
        ]
    return [
        ffmpeg_bin,
        "-y",
        "-i",
        str(video_path),
        "-i",
        str(mic_path),
        "-filter_complex",
        "[0:a][1:a]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map",
        "0:v:0",
        "-map",
        "[aout]",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        str(output_mp4),
    ]


def merge_mic_into_video(
    video_path: Path,
    mic_path: Path,
    mic_mode: str = "mix",
    ffmpeg_bin: Optional[str] = None,
    delete_sources: bool = True,
) -> Tuple[Optional[Path], str]:
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return None, "FFmpeg not found; kept separate mic audio file."
    if not video_path.is_file() or not mic_path.is_file() or mic_path.stat().st_size == 0:
        return None, "Mic recording missing or empty; skipped mic merge."

    merged_out = video_path.with_name(f"{video_path.stem}_mic.mp4")
    cmd = build_mic_merge_command(video_path, mic_path, merged_out, mic_mode=mic_mode, ffmpeg_bin=ffmpeg_path)
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=creationflags)
    if proc.returncode == 0 and merged_out.is_file() and merged_out.stat().st_size > 0:
        if delete_sources:
            for p in (video_path, mic_path):
                try:
                    p.unlink()
                except OSError:
                    pass
        mode_desc = "2 separate tracks" if mic_mode == "separate_tracks" else "mixed game+mic"
        return merged_out, f"Merged laptop mic ({mode_desc}): {merged_out.name}"
    return None, f"Mic merge failed (kept both files): {proc.stderr.strip()[-200:]}"


def parse_ffmpeg_streams(stderr_text: str) -> List[MediaStream]:
    """Parse Stream #0:N lines from `ffmpeg -i` stderr into MediaStream objects."""
    streams: List[MediaStream] = []
    pattern = re.compile(r"Stream\s+#(\d+:\d+)[^:]*:\s*(Video|Audio|Subtitle):\s*(.+)")
    for line in stderr_text.splitlines():
        m = pattern.search(line)
        if m:
            map_spec = m.group(1)
            stype = m.group(2)
            details = m.group(3).strip()
            codec = details.split(",")[0].split()[0]
            short_desc = details[:58] + ("..." if len(details) > 58 else "")
            streams.append(MediaStream(map_spec=map_spec, stream_type=stype, codec=codec, summary=short_desc))
    return streams


def probe_video_info(video_path: Path, ffmpeg_bin: Optional[str] = None) -> Tuple[Optional[float], bool]:
    """Inspect duration (seconds) and whether an audio stream exists using `ffmpeg -i`."""
    dur, streams = probe_media_details(video_path, ffmpeg_bin)
    has_audio = any(s.stream_type == "Audio" for s in streams) if streams else True
    return dur, has_audio


def probe_media_details(
    video_path: Path, ffmpeg_bin: Optional[str] = None
) -> Tuple[Optional[float], List[MediaStream]]:
    """Inspect duration and individual tracks/streams (LosslessCut Tracks panel)."""
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path or not video_path.is_file():
        return None, []
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(
            [ffmpeg_path, "-i", str(video_path)],
            capture_output=True,
            text=True,
            timeout=6,
            creationflags=creationflags,
        )
        stderr = proc.stderr
        duration: Optional[float] = None
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", stderr)
        if m:
            duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        streams = parse_ffmpeg_streams(stderr)
        return duration, streams
    except Exception:
        return None, []


def format_timestamp(seconds: float) -> str:
    sec = max(0.0, float(seconds))
    hrs = int(sec // 3600)
    mins = int((sec % 3600) // 60)
    rem = sec % 60
    return f"{hrs:02d}:{mins:02d}:{rem:05.2f}"


def parse_timestamp(ts: str) -> Optional[float]:
    s = ts.strip()
    if not s:
        return None
    try:
        if ":" not in s:
            return max(0.0, float(s))
        parts = [float(p) for p in s.split(":")]
        if len(parts) == 2:
            return max(0.0, parts[0] * 60.0 + parts[1])
        if len(parts) == 3:
            return max(0.0, parts[0] * 3600.0 + parts[1] * 60.0 + parts[2])
    except ValueError:
        return None
    return None


def _build_video_filters(
    rotate: str,
    crop_aspect: str,
    color_tone: str,
    speed: float = 1.0,
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    include_speed: bool = True,
) -> List[str]:
    vf: List[str] = []
    if rotate == "90_cw":
        vf.append("transpose=1")
    elif rotate == "90_ccw":
        vf.append("transpose=2")
    elif rotate == "180":
        vf.append("transpose=1,transpose=1")

    if crop_aspect == "16:9":
        vf.append("crop='trunc(min(iw,ih*16/9)/2)*2':'trunc(min(ih,iw*9/16)/2)*2'")
    elif crop_aspect == "9:16":
        vf.append("crop='trunc(min(iw,ih*9/16)/2)*2':'trunc(min(ih,iw*16/9)/2)*2'")
    elif crop_aspect == "1:1":
        vf.append("crop='trunc(min(iw,ih)/2)*2':'trunc(min(iw,ih)/2)*2'")
    elif crop_aspect == "4:5":
        vf.append("crop='trunc(min(iw,ih*4/5)/2)*2':'trunc(min(ih,iw*5/4)/2)*2'")

    if color_tone == "vibrant":
        vf.append("eq=saturation=1.28:contrast=1.08:brightness=0.02")
    elif color_tone == "warm_cinema":
        vf.append("colorbalance=rs=0.08:gs=0.02:bs=-0.06,eq=contrast=1.10:saturation=1.12")
    elif color_tone == "cool_moody":
        vf.append("colorbalance=rs=-0.06:gs=0.01:bs=0.09,eq=contrast=1.12:saturation=0.92")
    elif color_tone == "high_contrast":
        vf.append("eq=contrast=1.22:brightness=-0.02:saturation=1.08")
    elif color_tone == "bw":
        vf.append("hue=s=0,eq=contrast=1.15")

    if (
        abs(brightness) > 1e-3
        or abs(contrast - 1.0) > 1e-3
        or abs(saturation - 1.0) > 1e-3
    ):
        vf.append(
            f"eq=brightness={brightness:.2f}:contrast={contrast:.2f}:saturation={saturation:.2f}"
        )

    if include_speed and abs(speed - 1.0) > 1e-3:
        vf.append(f"setpts=PTS/{speed:.3f}")
    return vf


def extract_preview_frame_png(
    video_path: Path,
    timestamp_sec: float = 0.0,
    rotate: str = "none",
    crop_aspect: str = "original",
    color_tone: str = "original",
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    max_width: int = 560,
    max_height: int = 315,
    out_png: Optional[Path] = None,
    ffmpeg_bin: Optional[str] = None,
) -> Tuple[Optional[Path], Optional[str]]:
    """Render a live preview frame (PNG) with all visual edits applied (zero Pillow needed)."""
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return None, "FFmpeg not found."
    if not video_path.is_file():
        return None, "Video file not found."

    target_png = out_png or (Path(tempfile.gettempdir()) / "kurayamirec_preview_frame.png")
    vf = _build_video_filters(
        rotate=rotate,
        crop_aspect=crop_aspect,
        color_tone=color_tone,
        brightness=brightness,
        contrast=contrast,
        saturation=saturation,
        include_speed=False,
    )
    if max_width > 0 and max_height > 0:
        vf.append(f"scale=w={max_width}:h={max_height}:force_original_aspect_ratio=decrease")

    cmd = [
        ffmpeg_path,
        "-y",
        "-ss",
        f"{max(0.0, float(timestamp_sec)):.2f}",
        "-i",
        str(video_path),
        "-vframes",
        "1",
    ]
    if vf:
        cmd.extend(["-vf", ",".join(vf)])
    cmd.extend(["-f", "image2", str(target_png)])

    try:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=6, creationflags=creationflags)
        if proc.returncode == 0 and target_png.is_file() and target_png.stat().st_size > 0:
            return target_png, None
        return None, proc.stderr.strip()[-180:] or "Frame extract failed."
    except Exception as exc:
        return None, str(exc)


def extract_waveform_png(
    video_path: Path,
    width: int = 560,
    height: int = 54,
    out_png: Optional[Path] = None,
    ffmpeg_bin: Optional[str] = None,
    color: str = "#71717a",
) -> Tuple[Optional[Path], Optional[str]]:
    """Generate a monochrome audio waveform PNG for the timeline background."""
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path or not video_path.is_file():
        return None, "FFmpeg or video missing."
    wave_color = color.strip() if isinstance(color, str) else ""
    if not re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?|[a-zA-Z0-9_]+", wave_color):
        wave_color = "#71717a"
    target_png = out_png or (Path(tempfile.gettempdir()) / "kurayamirec_waveform.png")
    cmd = [
        ffmpeg_path,
        "-y",
        "-i",
        str(video_path),
        "-filter_complex",
        f"aformat=channel_layouts=mono,showwavespic=s={width}x{height}:colors={wave_color}",
        "-frames:v",
        "1",
        str(target_png),
    ]
    try:
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=12, creationflags=creationflags)
        if proc.returncode == 0 and target_png.is_file() and target_png.stat().st_size > 0:
            return target_png, None
        return None, "No audio track for waveform."
    except Exception as exc:
        return None, str(exc)


def build_ffplay_preview_command(
    input_path: Path,
    trim_start: str = "",
    trim_end: str = "",
    rotate: str = "none",
    crop_aspect: str = "original",
    color_tone: str = "original",
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    speed: float = 1.0,
    ffplay_bin: str = "ffplay",
) -> List[str]:
    cmd: List[str] = [
        ffplay_bin,
        "-window_title",
        "KurayamiRec Live Preview (Press Q or Esc to close)",
        "-x",
        "760",
        "-y",
        "428",
        "-autoexit",
    ]
    start_sec = parse_timestamp(trim_start)
    end_sec = parse_timestamp(trim_end)
    if start_sec is not None and start_sec > 0:
        cmd.extend(["-ss", f"{start_sec:.2f}"])
    if end_sec is not None:
        dur = end_sec - (start_sec or 0.0)
        if dur > 0.2:
            cmd.extend(["-t", f"{dur:.2f}"])

    vf = _build_video_filters(
        rotate=rotate,
        crop_aspect=crop_aspect,
        color_tone=color_tone,
        speed=speed,
        brightness=brightness,
        contrast=contrast,
        saturation=saturation,
        include_speed=True,
    )
    if vf:
        cmd.extend(["-vf", ",".join(vf)])
    if abs(speed - 1.0) > 1e-3:
        cmd.extend(["-af", f"atempo={speed:.3f}"])
    cmd.append(str(input_path))
    return cmd


def export_cut_segments(
    input_path: Path,
    output_path: Path,
    segments: List[Tuple[float, float]],
    merge_segments: bool = True,
    selected_maps: Optional[List[str]] = None,
    rotate: str = "none",
    crop_aspect: str = "original",
    color_tone: str = "original",
    speed: float = 1.0,
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    extra_clips: Optional[List[Path]] = None,
    ffmpeg_bin: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> Tuple[List[Path], str]:
    """LosslessCut-style multi-segment exporter (Instant Lossless Copy OR Smart Re-Encode with filters)."""
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return [], "FFmpeg not found."
    if not input_path.is_file():
        return [], f"Input file not found: {input_path}"

    valid_segs = [(max(0.0, s), e) for s, e in segments if e > s + 0.05]
    if not valid_segs:
        dur, _ = probe_video_info(input_path, ffmpeg_path)
        valid_segs = [(0.0, dur or 0.0)]

    vf_parts = _build_video_filters(
        rotate=rotate,
        crop_aspect=crop_aspect,
        color_tone=color_tone,
        speed=speed,
        brightness=brightness,
        contrast=contrast,
        saturation=saturation,
        include_speed=True,
    )
    is_lossless = (not vf_parts) and (not extra_clips)
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    output_path.parent.mkdir(parents=True, exist_ok=True)

    # Single-segment with extra_clips or re-encode -> delegate to run_quick_edit when 1 segment
    if len(valid_segs) == 1 and not is_lossless:
        s0, e0 = valid_segs[0]
        res, msg = run_quick_edit(
            input_path=input_path,
            output_path=output_path,
            trim_start=format_timestamp(s0) if s0 > 0 else "",
            trim_end=format_timestamp(e0) if e0 > 0 else "",
            rotate=rotate,
            crop_aspect=crop_aspect,
            color_tone=color_tone,
            speed=speed,
            brightness=brightness,
            contrast=contrast,
            saturation=saturation,
            extra_clips=extra_clips,
            ffmpeg_bin=ffmpeg_path,
            on_log=on_log,
        )
        return ([res] if res else []), msg

    # Multi-segment (or lossless single-segment) workflow
    produced: List[Path] = []
    temp_parts: List[Path] = []
    try:
        for idx, (s_sec, e_sec) in enumerate(valid_segs, start=1):
            if merge_segments and len(valid_segs) > 1:
                part_out = output_path.with_name(f"{output_path.stem}_cutpart{idx}.mp4")
                temp_parts.append(part_out)
            elif not merge_segments:
                part_out = output_path.with_name(f"{output_path.stem}_seg{idx}.mp4")
            else:
                part_out = output_path

            if is_lossless:
                cmd: List[str] = [ffmpeg_path, "-y"]
                if s_sec > 0:
                    cmd.extend(["-ss", format_timestamp(s_sec)])
                if e_sec > 0:
                    cmd.extend(["-to", format_timestamp(e_sec)])
                cmd.extend(["-i", str(input_path)])
                if selected_maps:
                    for mp in selected_maps:
                        cmd.extend(["-map", mp])
                cmd.extend(["-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart", str(part_out)])
                if on_log:
                    on_log(f"[Lossless Seg {idx}] $ {' '.join(cmd)}")
                proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=creationflags)
                if proc.returncode != 0 or not part_out.is_file():
                    return [], f"Segment {idx} failed: {proc.stderr.strip()[-200:]}"
                produced.append(part_out)
            else:
                res, msg = run_quick_edit(
                    input_path=input_path,
                    output_path=part_out,
                    trim_start=format_timestamp(s_sec),
                    trim_end=format_timestamp(e_sec),
                    rotate=rotate,
                    crop_aspect=crop_aspect,
                    color_tone=color_tone,
                    speed=speed,
                    brightness=brightness,
                    contrast=contrast,
                    saturation=saturation,
                    ffmpeg_bin=ffmpeg_path,
                    on_log=on_log,
                )
                if not res:
                    return [], f"Segment {idx} failed: {msg}"
                produced.append(res)

        if merge_segments and len(produced) > 1:
            if extra_clips:
                # Merge cut segments + external clips via run_quick_edit on first segment + rest
                res, msg = run_quick_edit(
                    input_path=produced[0],
                    output_path=output_path,
                    extra_clips=produced[1:] + list(extra_clips),
                    ffmpeg_bin=ffmpeg_path,
                    on_log=on_log,
                )
                for p in temp_parts:
                    try:
                        p.unlink()
                    except OSError:
                        pass
                return ([res] if res else []), msg

            stitched, smsg = stitch_segments_to_mp4(
                produced, output_path, ffmpeg_bin=ffmpeg_path, delete_parts=True
            )
            if stitched:
                mode_tag = "LosslessCut Instant" if is_lossless else "Smart Re-Encode"
                return [stitched], f"{mode_tag}: merged {len(valid_segs)} segments -> {stitched.name}"
            return [], smsg

        mode_tag = "LosslessCut Instant" if is_lossless else "Smart Re-Encode"
        return produced, f"{mode_tag}: exported {len(produced)} clip(s) cleanly."
    finally:
        pass


def build_editor_ffmpeg_command(
    input_path: Path,
    output_path: Path,
    trim_start: str = "",
    trim_end: str = "",
    rotate: str = "none",
    crop_aspect: str = "original",
    color_tone: str = "original",
    speed: float = 1.0,
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    append_clip_path: Optional[Path] = None,
    extra_clips: Optional[List[Path]] = None,
    include_audio: bool = True,
    ffmpeg_bin: str = "ffmpeg",
) -> List[str]:
    if rotate not in VALID_ROTATIONS:
        raise ValueError(f"Unsupported rotate: {rotate}")
    if crop_aspect not in VALID_CROP_ASPECTS:
        raise ValueError(f"Unsupported crop_aspect: {crop_aspect}")
    if color_tone not in VALID_COLOR_TONES:
        raise ValueError(f"Unsupported color_tone: {color_tone}")
    if not (0.5 <= speed <= 2.0):
        raise ValueError("speed must be between 0.5 and 2.0.")

    clips_to_append: List[Path] = []
    if extra_clips:
        clips_to_append.extend(extra_clips)
    elif append_clip_path is not None:
        clips_to_append.append(append_clip_path)

    vf_parts = _build_video_filters(
        rotate=rotate,
        crop_aspect=crop_aspect,
        color_tone=color_tone,
        speed=speed,
        brightness=brightness,
        contrast=contrast,
        saturation=saturation,
        include_speed=True,
    )
    t_start = trim_start.strip()
    t_end = trim_end.strip()

    if not vf_parts and not clips_to_append:
        cmd: List[str] = [ffmpeg_bin, "-y"]
        if t_start:
            cmd.extend(["-ss", t_start])
        if t_end:
            cmd.extend(["-to", t_end])
        cmd.extend(["-i", str(input_path), "-c", "copy", "-movflags", "+faststart", str(output_path)])
        return cmd

    if clips_to_append:
        cmd = [ffmpeg_bin, "-y"]
        if t_start:
            cmd.extend(["-ss", t_start])
        if t_end:
            cmd.extend(["-to", t_end])
        cmd.extend(["-i", str(input_path)])
        for clip in clips_to_append:
            cmd.extend(["-i", str(clip)])

        n_clips = 1 + len(clips_to_append)
        v0_chain = ",".join(vf_parts + ["setsar=1"]) if vf_parts else "setsar=1"
        fc_parts: List[str] = [f"[0:v]{v0_chain}[v0base]"]

        if len(clips_to_append) == 1:
            fc_parts.append(
                "[1:v][v0base]scale2ref=w=iw:h=ih:force_original_aspect_ratio=decrease[v1s][v0]"
            )
            fc_parts.append("[v1s]pad=iw:ih:(ow-iw)/2:(oh-ih)/2,setsar=1[v1]")
        else:
            split_labels = "".join(f"[v0ref{i}]" for i in range(n_clips))
            fc_parts.append(f"[v0base]split={n_clips}{split_labels}")
            fc_parts.append("[v0ref0]null[v0]")
            for idx in range(1, n_clips):
                fc_parts.append(
                    f"[{idx}:v][v0ref{idx}]scale2ref=w=iw:h=ih:force_original_aspect_ratio=decrease[v{idx}s][v{idx}drop]"
                )
                fc_parts.append(f"[v{idx}drop]nullsink")
                fc_parts.append(f"[v{idx}s]pad=iw:ih:(ow-iw)/2:(oh-ih)/2,setsar=1[v{idx}]")

        if include_audio:
            a0_chain = f"atempo={speed:.3f}" if abs(speed - 1.0) > 1e-3 else "anull"
            fc_parts.append(f"[0:a]{a0_chain}[a0]")
            concat_in = "[v0][a0]" + "".join(f"[v{i}][{i}:a]" for i in range(1, n_clips))
            fc_parts.append(f"{concat_in}concat=n={n_clips}:v=1:a=1[vout][aout]")
            cmd.extend(
                [
                    "-filter_complex",
                    ";".join(fc_parts),
                    "-map",
                    "[vout]",
                    "-map",
                    "[aout]",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "18",
                    "-preset",
                    "veryfast",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    str(output_path),
                ]
            )
        else:
            concat_in = "".join(f"[v{i}]" for i in range(n_clips))
            fc_parts.append(f"{concat_in}concat=n={n_clips}:v=1:a=0[vout]")
            cmd.extend(
                [
                    "-filter_complex",
                    ";".join(fc_parts),
                    "-map",
                    "[vout]",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "18",
                    "-preset",
                    "veryfast",
                    "-movflags",
                    "+faststart",
                    str(output_path),
                ]
            )
        return cmd

    cmd = [ffmpeg_bin, "-y"]
    if t_start:
        cmd.extend(["-ss", t_start])
    if t_end:
        cmd.extend(["-to", t_end])
    cmd.extend(["-i", str(input_path), "-vf", ",".join(vf_parts)])
    if include_audio and abs(speed - 1.0) > 1e-3:
        cmd.extend(["-af", f"atempo={speed:.3f}", "-c:a", "aac", "-b:a", "192k"])
    elif include_audio:
        cmd.extend(["-c:a", "copy"])
    else:
        cmd.append("-an")
    cmd.extend(
        [
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "18",
            "-preset",
            "veryfast",
            "-movflags",
            "+faststart",
            str(output_path),
        ]
    )
    return cmd


def run_quick_edit(
    input_path: Path,
    output_path: Path,
    trim_start: str = "",
    trim_end: str = "",
    rotate: str = "none",
    crop_aspect: str = "original",
    color_tone: str = "original",
    speed: float = 1.0,
    brightness: float = 0.0,
    contrast: float = 1.0,
    saturation: float = 1.0,
    append_clip_path: Optional[Path] = None,
    extra_clips: Optional[List[Path]] = None,
    ffmpeg_bin: Optional[str] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> Tuple[Optional[Path], str]:
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return None, "FFmpeg not found. Install FFmpeg to use Visual Editor."
    if not input_path.is_file():
        return None, f"Input video not found: {input_path}"

    clips_to_append = list(extra_clips) if extra_clips else ([append_clip_path] if append_clip_path else [])
    _, has_audio_all = probe_video_info(input_path, ffmpeg_path)
    for clip in clips_to_append:
        if not clip.is_file():
            return None, f"Clip not found: {clip}"
        _, has_a = probe_video_info(clip, ffmpeg_path)
        has_audio_all = has_audio_all and has_a

    output_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_editor_ffmpeg_command(
        input_path=input_path,
        output_path=output_path,
        trim_start=trim_start,
        trim_end=trim_end,
        rotate=rotate,
        crop_aspect=crop_aspect,
        color_tone=color_tone,
        speed=speed,
        brightness=brightness,
        contrast=contrast,
        saturation=saturation,
        extra_clips=clips_to_append if clips_to_append else None,
        include_audio=has_audio_all,
        ffmpeg_bin=ffmpeg_path,
    )
    if on_log:
        on_log(f"$ {' '.join(cmd)}")

    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=creationflags)
    if proc.returncode == 0 and output_path.is_file() and output_path.stat().st_size > 0:
        mb = output_path.stat().st_size / (1024 * 1024)
        return output_path, f"Exported edited video: {output_path.name} ({mb:.1f} MB)"
    return None, f"Export failed: {proc.stderr.strip()[-260:]}"


def stitch_segments_to_mp4(
    segments: List[Path],
    output_mp4: Path,
    ffmpeg_bin: Optional[str] = None,
    delete_parts: bool = True,
) -> Tuple[Optional[Path], str]:
    valid = [p for p in segments if p.is_file() and p.stat().st_size > 0]
    if not valid:
        return None, "No non-empty recording parts to stitch."
    if len(valid) == 1:
        return remux_mkv_to_mp4(valid[0], ffmpeg_bin=ffmpeg_bin, delete_source_mkv=delete_parts)

    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return None, f"FFmpeg not found; kept {len(valid)} separate recording parts."

    concat_list = output_mp4.with_suffix(".parts.txt")
    lines = [
        f"file '{str(p.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'"
        for p in valid
    ]
    concat_list.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        ffmpeg_path,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_list),
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        str(output_mp4),
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=creationflags)
    try:
        concat_list.unlink()
    except OSError:
        pass

    if proc.returncode == 0 and output_mp4.is_file() and output_mp4.stat().st_size > 0:
        if delete_parts:
            for p in valid:
                try:
                    p.unlink()
                except OSError:
                    pass
        return output_mp4, f"Stitched {len(valid)} parts seamlessly into {output_mp4.name}"
    return None, f"Stitch failed (kept {len(valid)} parts safely): {proc.stderr.strip()[-200:]}"


def build_replay_segment_command(
    source_path_or_url: str,
    buffer_dir: Path,
    segment_time: int = 6,
    segment_wrap: int = 12,
    ffmpeg_bin: str = "ffmpeg",
) -> List[str]:
    """Build an FFmpeg rolling segment-muxer command for a lightweight 30-60s .mkv replay buffer."""
    buffer_dir.mkdir(parents=True, exist_ok=True)
    pattern = str(buffer_dir / "replay_%02d.mkv")
    return [
        ffmpeg_bin,
        "-y",
        "-i",
        source_path_or_url,
        "-map",
        "0",
        "-c",
        "copy",
        "-f",
        "segment",
        "-segment_time",
        str(max(2, int(segment_time))),
        "-segment_wrap",
        str(max(2, int(segment_wrap))),
        "-reset_timestamps",
        "1",
        pattern,
    ]


def save_rolling_replay_buffer(
    buffer_dir: Path,
    output_mp4: Path,
    ffmpeg_bin: Optional[str] = None,
) -> Tuple[Optional[Path], str]:
    """Concatenate rolling .mkv replay segments in chronological order with -c copy."""
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return None, "FFmpeg not found; cannot save replay buffer."
    if not buffer_dir.is_dir():
        return None, "Replay buffer folder not found."
    segs = sorted(
        (p for p in buffer_dir.glob("replay_*.mkv") if p.is_file() and p.stat().st_size > 0),
        key=lambda p: p.stat().st_mtime,
    )
    if not segs:
        return None, "No rolling replay segments ready yet."
    return stitch_segments_to_mp4(segs, output_mp4, ffmpeg_bin=ffmpeg_path, delete_parts=False)


def remux_mkv_to_mp4(
    mkv_path: Path, ffmpeg_bin: Optional[str] = None, delete_source_mkv: bool = True
) -> Tuple[Optional[Path], str]:
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return None, "FFmpeg not found; kept crash-safe .mkv file."
    if not mkv_path.is_file() or mkv_path.stat().st_size == 0:
        return None, "Recorded .mkv is empty or missing; skipped remux."

    mp4_path = mkv_path.with_suffix(".mp4")
    # Check audio codec: Opus-in-MP4 plays silently in Windows Media Player / some editors.
    # Keep video 100% lossless (-c:v copy); convert non-AAC audio (e.g. opus) to AAC 192k.
    _, streams = probe_media_details(mkv_path, ffmpeg_path)
    audio_streams = [s for s in streams if s.stream_type == "Audio"]
    needs_audio_aac = any(s.codec.lower() not in ("aac", "mp3", "alac") for s in audio_streams)

    if needs_audio_aac:
        cmd = [
            ffmpeg_path,
            "-y",
            "-i",
            str(mkv_path),
            "-map",
            "0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            str(mp4_path),
        ]
    else:
        cmd = [
            ffmpeg_path,
            "-y",
            "-i",
            str(mkv_path),
            "-map",
            "0",
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(mp4_path),
        ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=creationflags)
    if proc.returncode == 0 and mp4_path.is_file() and mp4_path.stat().st_size > 0:
        if delete_source_mkv:
            try:
                mkv_path.unlink()
            except OSError:
                pass
        if not audio_streams:
            return mp4_path, f"Remuxed to {mp4_path.name} (WARNING: no audio track found in .mkv!)"
        note = "audio->AAC" if needs_audio_aac else "stream copy"
        return mp4_path, f"Remuxed losslessly to {mp4_path.name} ({note})"
    return None, f"FFmpeg remux failed (kept {mkv_path.name}): {proc.stderr.strip()[-200:]}"


def upscale_720p_to_1080p_landscape(
    source_path: Path, ffmpeg_bin: Optional[str] = None, delete_source: bool = False
) -> Tuple[Optional[Path], str]:
    """Optional fast Lanczos + unsharp 720p -> 1080p landscape upscale (only run when checked)."""
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return None, "FFmpeg not found; skipped 720p -> 1080p upscale."
    if not source_path.is_file() or source_path.stat().st_size == 0:
        return None, "Source file missing or empty; skipped 720p -> 1080p upscale."

    out_path = source_path.with_name(f"{source_path.stem}_1080p.mp4")
    vf = "scale=1920:1080:flags=lanczos,unsharp=3:3:0.5:3:3:0.0"
    cmd = [
        ffmpeg_path,
        "-y",
        "-i",
        str(source_path),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "18",
        "-preset",
        "veryfast",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=creationflags)
    if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0:
        if delete_source:
            try:
                source_path.unlink()
            except OSError:
                pass
        return out_path, f"Upscaled 720p -> 1080p landscape: {out_path.name}"
    return None, f"1080p landscape upscale failed (kept {source_path.name}): {proc.stderr.strip()[-200:]}"


def upscale_to_1080p_mp4(
    source_path: Path, ffmpeg_bin: Optional[str] = None, delete_source: bool = True
) -> Tuple[Optional[Path], str]:
    ffmpeg_path = ffmpeg_bin or find_binary("ffmpeg")
    if not ffmpeg_path:
        return None, "FFmpeg not found; skipped 1080p upscale."
    if not source_path.is_file() or source_path.stat().st_size == 0:
        return None, "Source file missing or empty; skipped 1080p upscale."

    out_path = source_path.with_name(f"{source_path.stem}_1080p.mp4")
    scale_filter = "scale='if(gte(iw,ih),-2,1080)':'if(gte(iw,ih),1080,-2)':flags=lanczos"
    cmd = [
        ffmpeg_path,
        "-y",
        "-i",
        str(source_path),
        "-vf",
        scale_filter,
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        "-crf",
        "17",
        "-preset",
        "veryfast",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(out_path),
    ]
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=creationflags)
    if proc.returncode == 0 and out_path.is_file() and out_path.stat().st_size > 0:
        if delete_source:
            try:
                source_path.unlink()
            except OSError:
                pass
        return out_path, f"Upscaled on PC to crisp 1080p: {out_path.name}"
    return None, f"1080p upscale failed (kept {source_path.name}): {proc.stderr.strip()[-200:]}"


def _remote_prefix(remote_dest: str) -> str:
    dest = (remote_dest or "gdrive:KurayamiRec").strip()
    if ":" in dest:
        return dest.split(":", 1)[0] + ":"
    return "gdrive:"


def check_gdrive_status(
    remote_dest: str = "gdrive:KurayamiRec",
    rclone_bin: Optional[str] = None,
) -> Tuple[bool, str]:
    """Verify rclone binary exists AND the target remote (e.g. gdrive:) is configured."""
    rclone_path = rclone_bin or find_binary("rclone")
    if not rclone_path:
        return False, "rclone not installed yet — click 'Setup GDrive' to download & sign in."
    prefix = _remote_prefix(remote_dest)
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        proc = subprocess.run(
            [rclone_path, "listremotes"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=creationflags,
        )
    except Exception as exc:
        return False, f"rclone check failed: {exc}"
    if proc.returncode != 0:
        return False, f"rclone error: {(proc.stderr or proc.stdout).strip()[-160:]}"
    remotes = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    if prefix not in remotes:
        return (
            False,
            f"rclone found, but remote '{prefix}' is not linked yet — click 'Setup GDrive' to sign in.",
        )
    return True, f"Google Drive linked ({prefix} -> {remote_dest.strip() or 'gdrive:KurayamiRec'})"


def get_gdrive_folder_url(
    remote_dest: str = "gdrive:KurayamiRec",
    rclone_bin: Optional[str] = None,
    ensure_exists: bool = True,
) -> Tuple[bool, str]:
    """Return the private Google Drive web URL for the remote folder without changing sharing."""
    rclone_path = rclone_bin or find_binary("rclone")
    if not rclone_path:
        return False, "rclone not installed yet — click 'Setup GDrive' first."
    ok_status, status_msg = check_gdrive_status(remote_dest, rclone_bin=rclone_path)
    if not ok_status:
        return False, status_msg

    dest = remote_dest.strip() or "gdrive:KurayamiRec"
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    if ensure_exists:
        subprocess.run(
            [rclone_path, "mkdir", dest],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=creationflags,
        )
    try:
        proc = subprocess.run(
            [rclone_path, "lsjson", "--stat", dest],
            capture_output=True,
            text=True,
            timeout=20,
            creationflags=creationflags,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            info = json.loads(proc.stdout)
            folder_id = str(info.get("ID") or "").strip()
            if folder_id:
                return True, f"https://drive.google.com/drive/folders/{folder_id}"
    except Exception:
        pass
    return True, "https://drive.google.com/drive/my-drive"


def move_to_gdrive(
    file_path: Path,
    remote_dest: str,
    rclone_bin: Optional[str] = None,
) -> Tuple[bool, str]:
    rclone_path = rclone_bin or find_binary("rclone")
    if not rclone_path:
        return (
            False,
            "rclone.exe not found; kept file locally. Click 'Setup GDrive' or run Setup_GDrive.bat.",
        )
    ok_status, status_msg = check_gdrive_status(remote_dest, rclone_bin=rclone_path)
    if not ok_status:
        return False, f"Kept file locally: {status_msg}"
    if not file_path.is_file() or file_path.stat().st_size == 0:
        return False, "Recording file missing or empty; skipped Google Drive upload."

    dest = remote_dest.strip() or "gdrive:KurayamiRec"
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    subprocess.run(
        [rclone_path, "mkdir", dest],
        capture_output=True,
        text=True,
        creationflags=creationflags,
    )
    cmd = [rclone_path, "move", str(file_path), dest, "--stats-one-line", "-v"]
    proc = subprocess.run(cmd, capture_output=True, text=True, creationflags=creationflags)
    if proc.returncode == 0:
        ok_url, url = get_gdrive_folder_url(dest, rclone_bin=rclone_path, ensure_exists=False)
        link_note = f" | Folder: {url}" if ok_url and url.startswith("http") else ""
        return True, f"Moved to {dest}/{file_path.name} (local copy deleted; 0 MB left on PC).{link_note}"
    err_tail = (proc.stderr or proc.stdout).strip()[-240:]
    return False, f"GDrive move failed (local file kept safely): {err_tail}"


def load_gdrive_queue(queue_path: Path) -> List[Dict]:
    if not queue_path.is_file():
        return []
    try:
        data = json.loads(queue_path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_gdrive_queue(queue_path: Path, items: List[Dict]) -> None:
    queue_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = queue_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(items, indent=2), encoding="utf-8")
    tmp.replace(queue_path)


def enqueue_gdrive_file(
    queue_path: Path, file_path: Path, remote_dest: str, reason: str = ""
) -> int:
    """Queue a finished recording locally when offline or OAuth fails."""
    items = load_gdrive_queue(queue_path)
    resolved = str(file_path.resolve())
    if not any(item.get("path") == resolved for item in items):
        items.append(
            {
                "path": resolved,
                "remote": remote_dest.strip() or "gdrive:KurayamiRec",
                "reason": reason,
                "queued_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
        )
        _save_gdrive_queue(queue_path, items)
    return len(items)


def flush_gdrive_queue(
    queue_path: Path,
    default_remote: str = "gdrive:KurayamiRec",
    rclone_bin: Optional[str] = None,
) -> Tuple[int, int, str]:
    """Retry uploading all queued local files to Google Drive. Returns (uploaded, remaining, message)."""
    items = load_gdrive_queue(queue_path)
    if not items:
        return 0, 0, "Google Drive queue is empty."

    remaining: List[Dict] = []
    uploaded = 0
    last_err = ""
    for item in items:
        p = Path(item.get("path", ""))
        remote = (item.get("remote") or default_remote or "gdrive:KurayamiRec").strip()
        if not p.is_file() or p.stat().st_size == 0:
            continue  # drop missing/deleted entries
        ok, msg = move_to_gdrive(p, remote, rclone_bin=rclone_bin)
        if ok:
            uploaded += 1
        else:
            item["reason"] = msg
            remaining.append(item)
            last_err = msg

    _save_gdrive_queue(queue_path, remaining)
    if remaining:
        return uploaded, len(remaining), f"Uploaded {uploaded}, {len(remaining)} still queued. {last_err}"
    return uploaded, 0, f"Queue flushed: uploaded {uploaded} file(s) to Google Drive."


def upload_pending_recordings(
    folder_path: Path,
    remote_dest: str = "gdrive:KurayamiRec",
    rclone_bin: Optional[str] = None,
) -> Tuple[bool, str]:
    """Move all existing local video clips in folder_path up to Google Drive."""
    rclone_path = rclone_bin or find_binary("rclone")
    ok_status, status_msg = check_gdrive_status(remote_dest, rclone_bin=rclone_path)
    if not ok_status:
        return False, status_msg
    if not folder_path.is_dir():
        return False, f"Recordings folder not found: {folder_path}"

    exts = {".mp4", ".mkv", ".mov", ".webm"}
    clips = sorted(
        p for p in folder_path.iterdir()
        if p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 0
    )
    if not clips:
        return False, f"No local clips found in {folder_path} to upload."

    uploaded = 0
    failures = []
    for clip in clips:
        ok, msg = move_to_gdrive(clip, remote_dest, rclone_bin=rclone_path)
        if ok:
            uploaded += 1
        else:
            failures.append(f"{clip.name}: {msg}")

    ok_url, url = get_gdrive_folder_url(remote_dest, rclone_bin=rclone_path, ensure_exists=False)
    link_note = f"\nLink: {url}" if ok_url and url.startswith("http") else ""
    if failures:
        return (
            uploaded > 0,
            f"Uploaded {uploaded}/{len(clips)} clip(s) to {remote_dest}. Failed: {failures[0]}{link_note}",
        )
    return True, f"Uploaded all {uploaded} clip(s) to {remote_dest} (local copies cleaned up).{link_note}"


class RecordingSession:
    """Manages scrcpy subprocess + optional companion laptop mic + auto-reconnect + highlight/replay + GDrive queue."""

    def __init__(
        self,
        config: RecordingConfig,
        output_path: Path,
        scrcpy_bin: str,
        on_log: Optional[Callable[[str], None]] = None,
        on_exit: Optional[Callable[[int, Path, Optional[Path], bool], None]] = None,
        on_status: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.config = config
        self.output_path = output_path
        self.scrcpy_bin = scrcpy_bin
        self.on_log = on_log
        self.on_exit = on_exit
        self.on_status = on_status
        self.cmd = build_scrcpy_command(config, output_path, scrcpy_bin)
        self.process: Optional[subprocess.Popen] = None
        self.mic_process: Optional[subprocess.Popen] = None
        self.mic_path: Optional[Path] = None
        self.start_time: Optional[float] = None
        self._stop_requested = False
        self._active = False
        self.reconnecting = False
        self.connection_state: str = config.connection_mode or "usb"
        self.queued_for_gdrive: bool = False
        self.last_has_audio: Optional[bool] = None
        self.part_number = 1
        self.segments: List[Path] = []
        self.saved_highlights: List[Path] = []

    def _set_connection_state(self, state: str) -> None:
        self.connection_state = state
        if self.on_status:
            self.on_status(state)

    def _emit(self, text: str) -> None:
        if self.on_log:
            self.on_log(text)

    def _segment_path(self, part_num: int) -> Path:
        if part_num == 1:
            return self.output_path
        return self.output_path.with_name(
            f"{self.output_path.stem}_part{part_num}{self.output_path.suffix}"
        )

    @property
    def current_segment_path(self) -> Path:
        return self.segments[-1] if self.segments else self.output_path

    def start(self) -> None:
        self._stop_requested = False
        self._active = True
        self.reconnecting = False
        self.part_number = 1
        self.segments = []
        self.saved_highlights = []
        self.start_time = time.time()
        self._start_mic_capture()
        threading.Thread(target=self._run_loop, daemon=True).start()

    def _start_mic_capture(self) -> None:
        if not self.config.record_mic or not self.config.mic_device or os.name != "nt":
            return
        ffmpeg_path = find_binary("ffmpeg")
        if not ffmpeg_path:
            self._emit("Laptop Mic requested, but FFmpeg not found; recording phone audio only.")
            return
        self.mic_path = self.output_path.with_name(f"{self.output_path.stem}_mic.m4a")
        mic_cmd = [
            ffmpeg_path,
            "-y",
            "-f",
            "dshow",
            "-i",
            f"audio={self.config.mic_device}",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            str(self.mic_path),
        ]
        try:
            self.mic_process = subprocess.Popen(
                mic_cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            self._emit(f"Laptop Mic active: {self.config.mic_device} ({self.config.mic_mode})")
        except Exception as exc:
            self._emit(f"Could not start laptop mic: {exc}")
            self.mic_process = None
            self.mic_path = None

    def _stop_mic_capture(self) -> None:
        if not self.mic_process or self.mic_process.poll() is not None:
            return
        try:
            if self.mic_process.stdin:
                self.mic_process.stdin.write(b"q\n")
                self.mic_process.stdin.flush()
            self.mic_process.wait(timeout=4)
        except Exception:
            try:
                self.mic_process.terminate()
                self.mic_process.wait(timeout=2)
            except Exception:
                pass

    def _spawn_part(self, seg_path: Path) -> int:
        cmd = build_scrcpy_command(self.config, seg_path, self.scrcpy_bin)
        kwargs: Dict = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "bufsize": 1,
        }
        if os.name == "nt":
            kwargs["creationflags"] = (
                subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            )
        else:
            kwargs["start_new_session"] = True

        self._emit(f"$ {' '.join(cmd)}")
        self.process = subprocess.Popen(cmd, **kwargs)
        if self.process.stdout:
            for line in self.process.stdout:
                self._emit(line.rstrip())
        return self.process.wait()

    def _wait_for_reconnect(self) -> bool:
        self.reconnecting = True
        self._set_connection_state("reconnecting")
        self._emit(
            f"Connection dropped! Part {self.part_number} saved safely. Waiting for phone to reconnect..."
        )
        while not self._stop_requested:
            devices, _ = list_adb_devices()
            ready = [d for d in devices if d.state == "device"]
            if ready:
                if not (
                    self.config.device_serial
                    and any(d.serial == self.config.device_serial for d in ready)
                ):
                    self.config.device_serial = ready[0].serial
                self.reconnecting = False
                self._set_connection_state(self.config.connection_mode or "usb")
                return True
            time.sleep(1.5)
        self.reconnecting = False
        return False

    def _run_loop(self) -> None:
        rc = 0
        dropped = False
        self._set_connection_state(self.config.connection_mode or "usb")
        while not self._stop_requested:
            seg_path = self._segment_path(self.part_number)
            self.segments.append(seg_path)
            rc = self._spawn_part(seg_path)

            if self._stop_requested:
                break

            if self.config.auto_reconnect:
                if not self._wait_for_reconnect():
                    dropped = True
                    break
                self.part_number += 1
                self._emit(f"Phone reconnected! Auto-resuming recording (Part {self.part_number})...")
            else:
                dropped = True
                self._set_connection_state("dropped")
                self._emit(
                    f"Connection dropped! Saved current segment safely: {seg_path.name}"
                )
                break

        if dropped:
            self._set_connection_state("dropped")

        self._stop_mic_capture()
        self._active = False
        valid_parts = [p for p in self.segments if p.is_file() and p.stat().st_size > 0]
        final_mp4: Optional[Path] = None

        if self.config.replay_buffer_only:
            for p in valid_parts:
                try:
                    p.unlink()
                except OSError:
                    pass
            if self.mic_path and self.mic_path.is_file():
                try:
                    self.mic_path.unlink()
                except OSError:
                    pass
            self._emit(
                f"Replay Buffer Only: deleted full raw buffer (kept {len(self.saved_highlights)} highlight clip(s))."
            )
            if self.on_exit:
                self.on_exit(rc, self.output_path, None, False)
            return

        if len(valid_parts) > 1:
            self._emit(f"Finalizing: stitching {len(valid_parts)} parts into one seamless MP4...")
            stitched_target = self.output_path.with_suffix(".mp4")
            final_mp4, msg = stitch_segments_to_mp4(valid_parts, stitched_target, delete_parts=True)
            self._emit(msg)
            if final_mp4 and self.config.optimization_mode == "ultra_light_upscale":
                self._emit("Optimization Mode: upscaling stitched video to 1080p MP4 on PC...")
                up_mp4, umsg = upscale_to_1080p_mp4(final_mp4, delete_source=True)
                self._emit(umsg)
                if up_mp4:
                    final_mp4 = up_mp4
        elif len(valid_parts) == 1:
            src_file = valid_parts[0]
            if self.config.optimization_mode == "ultra_light_upscale":
                self._emit("Optimization Mode: upscaling lightweight capture to 1080p MP4 on PC...")
                final_mp4, msg = upscale_to_1080p_mp4(src_file, delete_source=True)
                self._emit(msg)
            elif src_file.suffix.lower() == ".mkv" and self.config.auto_remux_mp4:
                self._emit("Finalizing: remuxing .mkv -> .mp4 (-map 0 -c copy)...")
                final_mp4, msg = remux_mkv_to_mp4(src_file, delete_source_mkv=True)
                self._emit(msg)

        if self.config.upscale_720p_to_1080p:
            upscale_src = final_mp4 or (valid_parts[0] if valid_parts else None)
            if upscale_src and upscale_src.is_file() and upscale_src.stat().st_size > 0:
                self._emit("Optional upscale: 720p -> 1080p Landscape (Lanczos + unsharp)...")
                up_out, umsg = upscale_720p_to_1080p_landscape(upscale_src, delete_source=False)
                self._emit(umsg)
                if up_out:
                    final_mp4 = up_out

        target_for_mic = final_mp4 or (valid_parts[0] if valid_parts else None)
        if target_for_mic and self.mic_path and self.mic_path.is_file() and self.mic_path.stat().st_size > 0:
            self._emit(f"Finalizing: merging laptop mic ({self.config.mic_mode})...")
            merged, mmsg = merge_mic_into_video(
                target_for_mic, self.mic_path, mic_mode=self.config.mic_mode, delete_sources=True
            )
            self._emit(mmsg)
            if merged:
                final_mp4 = merged

        target_file = final_mp4 or (valid_parts[0] if valid_parts else self.output_path)
        self.last_has_audio = None
        if self.config.record_audio and target_file.is_file() and target_file.stat().st_size > 0:
            _, streams = probe_media_details(target_file)
            if streams:
                has_a = any(s.stream_type == "Audio" for s in streams)
                self.last_has_audio = has_a
                if not has_a:
                    self._emit(
                        "[WARNING] No audio track was captured! Check that phone media volume is up, "
                        "no headset/call is hijacking audio, or try Audio Codec = opus / Enable Hear Game on Phone Too."
                    )
        moved_to_cloud = False
        self.queued_for_gdrive = False
        if self.config.gdrive_auto_move and target_file.is_file() and target_file.stat().st_size > 0:
            queue_path = self.output_path.parent / GDRIVE_QUEUE_FILENAME
            if self.config.connection_mode == "hotspot":
                cnt = enqueue_gdrive_file(
                    queue_path, target_file, self.config.gdrive_remote, reason="offline hotspot mode"
                )
                self.queued_for_gdrive = True
                self._emit(
                    f"Offline 5 GHz Hotspot mode: queued {target_file.name} locally for Google Drive ({cnt} in queue)."
                )
            else:
                self._emit(f"Uploading to {self.config.gdrive_remote} and freeing laptop storage...")
                moved_to_cloud, gmsg = move_to_gdrive(target_file, self.config.gdrive_remote)
                self._emit(gmsg)
                if not moved_to_cloud:
                    cnt = enqueue_gdrive_file(
                        queue_path, target_file, self.config.gdrive_remote, reason=gmsg
                    )
                    self.queued_for_gdrive = True
                    self._emit(
                        f"Queued {target_file.name} locally for later Drive sync ({cnt} in queue)."
                    )

        if self.on_exit:
            self.on_exit(rc, self.output_path, final_mp4, moved_to_cloud)

    def stop(self, timeout: float = 5.0) -> None:
        self._stop_requested = True
        if not self.process or self.process.poll() is not None:
            return
        self._emit("Stopping recording gracefully...")
        try:
            if os.name == "nt":
                self.process.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                self.process.send_signal(signal.SIGINT)
            self.process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._emit("Graceful stop timed out; terminating process...")
            self.process.terminate()
        except Exception as exc:
            self._emit(f"Stop signal fallback ({exc}); terminating process...")
            self.process.terminate()

    @property
    def is_running(self) -> bool:
        return self._active

    @property
    def elapsed_seconds(self) -> float:
        if not self.start_time:
            return 0.0
        return max(0.0, time.time() - self.start_time)

    @property
    def file_size_mb(self) -> float:
        total = 0
        for p in self.segments:
            if p.is_file():
                total += p.stat().st_size
        return total / (1024 * 1024)
