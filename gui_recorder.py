"""JobertRec v3.3 — Studio Recorder + LosslessCut-Style Visual Editor (Tkinter, zero pip installs).

Matches JobertRec's dark theme (#14161b / #1d2028 / #3b82f6) across both tabs:
- Tab 1 (Recorder): USB & 1-Click Wi-Fi ADB, Optimization Mode, Auto-Reconnect & Stitch,
  Global Hotkeys (F9 Rec / F10 Highlight) + Beep, Optional Laptop-Only Phone Temp & Battery HUD,
  Instant Replay / Highlight Mode, Laptop Mic Options (Mix / Separate 2 Tracks), and Google Drive Zero-Storage.
- Tab 2 (LosslessCut Editor): Multi-Segment Cut Timeline with Real Audio Waveform, Set Start (I) / Set End (O) /
  Split (S), Instant Lossless Copy OR Smart Re-Encode, Merge vs Separate Segment Export, Track/Stream Selector,
  1-Click Snapshot PNG, Live FFplay Preview, Crop/Rotate/Tone Sliders, and Multi-Clip Merge.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import tempfile
import threading
import webbrowser
import tkinter as tk
from dataclasses import asdict
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from typing import Callable, Dict, List, Optional, Tuple

from recorder_core import (
    BASE_DIR,
    GDRIVE_QUEUE_FILENAME,
    AdbDevice,
    EncoderInfo,
    MediaStream,
    RecordingConfig,
    RecordingSession,
    build_ffplay_preview_command,
    build_scrcpy_command,
    connect_dual_wireless,
    connect_single_wireless,
    create_desktop_shortcut,
    detect_hotspot_gateway_ip,
    disconnect_wireless_adb,
    export_cut_segments,
    extract_preview_frame_png,
    extract_waveform_png,
    find_binary,
    flush_gdrive_queue,
    format_timestamp,
    get_phone_battery_info,
    list_adb_devices,
    list_scrcpy_encoders,
    list_windows_mics,
    load_gdrive_queue,
    load_presets,
    make_output_path,
    check_gdrive_status,
    get_gdrive_folder_url,
    move_to_gdrive,
    pick_best_hw_encoder,
    upload_pending_recordings,
    play_beep,
    probe_media_details,
    save_highlight_clip,
    save_presets,
    switch_device_to_wifi,
)

BG = "#14161b"
CARD = "#1d2028"
INPUT_BG = "#262a34"
BTN_BG = "#2c313d"
FG = "#e8ecf2"
MUTED = "#9aa4b2"
ACCENT = "#3b82f6"
DANGER = "#ef4444"
SUCCESS = "#22c55e"
WARN = "#f59e0b"

SEG_COLORS = ["#2563eb", "#059669", "#7c3aed", "#d97706", "#db2777", "#0891b2"]

OPT_LABELS = {
    "off": "Off (Manual Settings)",
    "low_lag_gaming": "Low-Lag Gaming (Zero Touch Delay)",
    "ultra_light_upscale": "Ultra-Light 3D (1600px -> Auto-Upscale 1080p)",
}
OPT_LABEL_TO_KEY = {v: k for k, v in OPT_LABELS.items()}

MIC_MODE_LABELS = {
    "mix": "Mix Game + Mic (1 Track)",
    "separate_tracks": "Separate 2 Tracks (For Editing)",
}
MIC_MODE_LABEL_TO_KEY = {v: k for k, v in MIC_MODE_LABELS.items()}

BITRATE_MODE_LABELS = {
    0: "Default",
    1: "1 — VBR (USB / Strong 5 GHz)",
    2: "2 — CBR (Wireless Stability)",
}
BITRATE_MODE_LABEL_TO_KEY = {v: k for k, v in BITRATE_MODE_LABELS.items()}

CONN_BADGE_MAP = {
    "usb": ("USB", SUCCESS),
    "router": ("Wi-Fi Router", SUCCESS),
    "hotspot": ("5 GHz Hotspot", "#38bdf8"),
    "reconnecting": ("Reconnecting...", WARN),
    "dropped": ("Dropped", DANGER),
}


class WindowsHotkeyListener:
    """Zero-dependency Windows global hotkey listener (F9 = Start/Stop, F10 = Highlight)."""

    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012
    VK_F9 = 0x78
    VK_F10 = 0x79
    HOTKEY_F9 = 101
    HOTKEY_F10 = 102

    def __init__(self, on_f9: Callable[[], None], on_f10: Callable[[], None]) -> None:
        self.on_f9 = on_f9
        self.on_f10 = on_f10
        self._thread: Optional[threading.Thread] = None
        self._thread_id: Optional[int] = None
        self._running = False

    def start(self) -> bool:
        if os.name != "nt" or self._running:
            return False
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if os.name == "nt" and self._thread_id:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, self.WM_QUIT, 0, 0)
            except Exception:
                pass

    def _loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()

        class MSG(ctypes.Structure):
            _fields_ = [
                ("hwnd", ctypes.c_void_p),
                ("message", ctypes.c_uint),
                ("wParam", ctypes.c_size_t),
                ("lParam", ctypes.c_ssize_t),
                ("time", ctypes.c_uint),
                ("pt_x", ctypes.c_long),
                ("pt_y", ctypes.c_long),
            ]

        user32.RegisterHotKey(None, self.HOTKEY_F9, 0, self.VK_F9)
        user32.RegisterHotKey(None, self.HOTKEY_F10, 0, self.VK_F10)
        msg = MSG()
        try:
            while self._running and user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == self.WM_HOTKEY:
                    if msg.wParam == self.HOTKEY_F9:
                        self.on_f9()
                    elif msg.wParam == self.HOTKEY_F10:
                        self.on_f10()
        finally:
            user32.UnregisterHotKey(None, self.HOTKEY_F9)
            user32.UnregisterHotKey(None, self.HOTKEY_F10)
            self._running = False


class StartupGuideDialog(tk.Toplevel):
    """Pre-flight setup guide, live checks, Desktop shortcut creator, and Google Drive option."""

    def __init__(self, parent: "JobertRecApp") -> None:
        super().__init__(parent)
        self.parent = parent
        self.title("JobertRec v3.3 — Before You Start")
        self.geometry("710x670")
        self.minsize(660, 620)
        self.configure(bg=BG)
        self.transient(parent)
        self.grab_set()

        self.var_show_again = tk.BooleanVar(
            value=bool(parent.presets_data.get("show_startup_guide", True))
        )

        tk.Label(
            self,
            text="JobertRec v3.3 — Before You Start",
            bg=BG,
            fg=FG,
            font=("Segoe UI", 14, "bold"),
        ).pack(anchor="w", padx=18, pady=(16, 4))
        tk.Label(
            self,
            text="Check your connection, storage mode, or add a Desktop shortcut, then click Continue to App.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=18, pady=(0, 10))

        status_card = tk.Frame(self, bg=CARD, padx=14, pady=10)
        status_card.pack(fill="x", padx=18, pady=(0, 10))
        tk.Label(
            status_card, text="Live System Check", bg=CARD, fg=FG, font=("Segoe UI", 10, "bold")
        ).pack(anchor="w", pady=(0, 6))

        self.lbl_check_scrcpy = tk.Label(status_card, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.lbl_check_scrcpy.pack(fill="x", pady=1)
        self.lbl_check_phone = tk.Label(status_card, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.lbl_check_phone.pack(fill="x", pady=1)
        self.lbl_check_ffmpeg = tk.Label(status_card, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.lbl_check_ffmpeg.pack(fill="x", pady=1)
        self.lbl_check_rclone = tk.Label(status_card, bg=CARD, fg=MUTED, font=("Segoe UI", 9), anchor="w")
        self.lbl_check_rclone.pack(fill="x", pady=1)

        gd_card = tk.Frame(self, bg=CARD, padx=14, pady=10)
        gd_card.pack(fill="x", padx=18, pady=(0, 10))
        tk.Label(
            gd_card,
            text="Storage Mode & Quick Actions",
            bg=CARD,
            fg="#93c5fd",
            font=("Segoe UI", 10, "bold"),
        ).pack(anchor="w", pady=(0, 4))

        gd_row = tk.Frame(gd_card, bg=CARD)
        gd_row.pack(fill="x", pady=(2, 6))
        ttk.Checkbutton(
            gd_row,
            text="Use Google Drive Only (Auto-Upload & Delete Local Copy — 0 MB on PC)",
            variable=self.parent.var_gdrive_move,
        ).pack(side="left")
        tk.Button(
            gd_row,
            text="Setup Google Drive",
            command=self._launch_gdrive_setup,
            bg="#2563eb",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=4,
            cursor="hand2",
        ).pack(side="right")

        sc_row = tk.Frame(gd_card, bg=CARD)
        sc_row.pack(fill="x", pady=(2, 0))
        self.lbl_shortcut_status = tk.Label(
            sc_row,
            text="Pin JobertRec to your Windows Desktop for 1-click launching:",
            bg=CARD,
            fg=MUTED,
            font=("Segoe UI", 9),
        )
        self.lbl_shortcut_status.pack(side="left")
        tk.Button(
            sc_row,
            text="Create Desktop Shortcut",
            command=self._make_shortcut,
            bg=BTN_BG,
            fg=FG,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=4,
            cursor="hand2",
        ).pack(side="right")

        steps_card = tk.Frame(self, bg=CARD, padx=14, pady=12)
        steps_card.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        tk.Label(
            steps_card, text="Quick Instructions", bg=CARD, fg=FG, font=("Segoe UI", 10, "bold")
        ).pack(anchor="w", pady=(0, 6))

        steps = [
            (
                "1. Connect Your Phone (USB or Switch to Wi-Fi)",
                "Enable USB debugging, plug in your cable, and tap 'Allow'. Loose cable? Click 'Switch to Wi-Fi' and unplug!",
            ),
            (
                "2. Hotkeys & Instant Highlights (F9 / F10)",
                "Press F9 anywhere on your laptop to Start/Stop recording (with audio beep). Press F10 while recording to save the last 30s/60s highlight!",
            ),
            (
                "3. Laptop-Only Temp HUD & Optional Mic",
                "Toggle 'Show Phone Temp & Battery HUD' (laptop UI only) or enable Laptop Mic (Mix or Separate 2 Tracks) inside the Recorder tab.",
            ),
            (
                "4. LosslessCut-Style Editor Tab",
                "Switch to 'LosslessCut Editor' for waveform scrubbing, multi-segment cutting (I / O / S), instant lossless export, track toggles, snapshots, crop, rotate & tone.",
            ),
        ]
        for title, body in steps:
            tk.Label(
                steps_card, text=title, bg=CARD, fg="#93c5fd", font=("Segoe UI", 9, "bold"), anchor="w"
            ).pack(fill="x", pady=(4, 0))
            tk.Label(
                steps_card,
                text=body,
                bg=CARD,
                fg=FG,
                font=("Segoe UI", 9),
                anchor="w",
                justify="left",
                wraplength=630,
            ).pack(fill="x", padx=(10, 0), pady=(1, 2))

        footer = tk.Frame(self, bg=BG)
        footer.pack(fill="x", padx=18, pady=(0, 16))
        ttk.Checkbutton(
            footer, text="Show this guide on startup", variable=self.var_show_again
        ).pack(side="left")

        tk.Button(
            footer,
            text="Continue to App ->",
            command=self._continue,
            bg=ACCENT,
            fg="#ffffff",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=18,
            pady=7,
            cursor="hand2",
        ).pack(side="right")

        tk.Button(
            footer,
            text="Refresh Checks",
            command=self._run_checks,
            bg=BTN_BG,
            fg=FG,
            font=("Segoe UI", 9),
            relief="flat",
            padx=12,
            pady=7,
            cursor="hand2",
        ).pack(side="right", padx=(0, 8))

        self._run_checks()
        self.protocol("WM_DELETE_WINDOW", self._continue)

        self.update_idletasks()
        px = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_width()) // 2)
        py = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_height()) // 2)
        self.geometry(f"+{px}+{py}")

    def _make_shortcut(self) -> None:
        ok, msg = create_desktop_shortcut(BASE_DIR, "JobertRec")
        self.lbl_shortcut_status.configure(text=msg, fg=SUCCESS if ok else DANGER)
        self.parent._log(msg)

    def _launch_gdrive_setup(self) -> None:
        self.parent._launch_gdrive_setup()
        self.lbl_check_rclone.configure(
            text="[RUNNING] Finish Google sign-in in the popup window, then click Refresh Checks",
            fg=WARN,
        )

    def _run_checks(self) -> None:
        scrcpy_ok = bool(find_binary("scrcpy"))
        ffmpeg_ok = bool(find_binary("ffmpeg"))
        rclone_ok, rclone_msg = check_gdrive_status(self.parent.var_gdrive_remote.get())
        devices, _ = list_adb_devices()
        ready_phones = [d for d in devices if d.state == "device"]

        if scrcpy_ok:
            self.lbl_check_scrcpy.configure(text="[OK] scrcpy & adb found", fg=SUCCESS)
        else:
            self.lbl_check_scrcpy.configure(
                text="[MISSING] scrcpy.exe not found (extract scrcpy-win64 into ./scrcpy/)", fg=DANGER
            )

        if ready_phones:
            self.lbl_check_phone.configure(
                text=f"[OK] Phone connected: {ready_phones[0].display_name}", fg=SUCCESS
            )
        elif devices:
            self.lbl_check_phone.configure(
                text="[ACTION] Phone detected — tap 'Allow USB debugging' on your phone", fg=WARN
            )
        else:
            self.lbl_check_phone.configure(
                text="[WAITING] No phone detected yet (plug in cable & click Refresh Checks)", fg=WARN
            )

        if ffmpeg_ok:
            self.lbl_check_ffmpeg.configure(
                text="[OK] FFmpeg found (LosslessCut Editor, Waveforms, Highlights & 1080p Upscale ready)",
                fg=SUCCESS,
            )
        else:
            self.lbl_check_ffmpeg.configure(
                text="[OPTIONAL] FFmpeg not found (MKV recordings work; needed for Editor)", fg=MUTED
            )

        if rclone_ok:
            self.lbl_check_rclone.configure(text=f"[OK] {rclone_msg}", fg=SUCCESS)
        else:
            self.lbl_check_rclone.configure(
                text=f"[OPTIONAL] {rclone_msg}", fg=MUTED
            )

    def _continue(self) -> None:
        self.parent.presets_data["show_startup_guide"] = bool(self.var_show_again.get())
        try:
            save_presets(self.parent.presets_data)
        except Exception:
            pass
        self.parent.refresh_devices()
        self.grab_release()
        self.destroy()


class JobertRecApp(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title("JobertRec v3.3 — Studio Recorder & LosslessCut Editor")
        self.geometry("1060x860")
        self.minsize(980, 780)
        self.configure(bg=BG)

        self.presets_data: Dict = load_presets()
        self.devices: List[AdbDevice] = []
        self.encoders: List[EncoderInfo] = []
        self.connection_mode: str = "usb"
        self.session: Optional[RecordingSession] = None
        self.last_recorded_file: Optional[Path] = None
        self.last_edited_file: Optional[Path] = None
        self._hud_poll_job: Optional[str] = None
        self._advanced_open: bool = False

        # LosslessCut Editor state
        self.ed_duration: float = 0.0
        self.ed_playhead: float = 0.0
        self.ed_segments: List[List[float]] = []  # [[start, end], ...]
        self.ed_active_seg_idx: int = 0
        self.ed_streams: List[MediaStream] = []
        self.ed_stream_vars: List[Tuple[str, tk.BooleanVar]] = []
        self.ed_extra_clips: List[Path] = []
        self._ed_preview_photo: Optional[tk.PhotoImage] = None
        self._ed_wave_photo: Optional[tk.PhotoImage] = None
        self._ed_preview_job: Optional[str] = None
        self._ed_preview_seq: int = 0
        self._ed_preview_png = Path(tempfile.gettempdir()) / "jobertrec_live_preview.png"
        self._ed_wave_png = Path(tempfile.gettempdir()) / "jobertrec_waveform.png"

        self.hotkey_listener = WindowsHotkeyListener(
            on_f9=lambda: self.after(0, self._hotkey_f9_triggered),
            on_f10=lambda: self.after(0, self._hotkey_f10_triggered),
        )

        self._init_styles()
        self._init_vars()
        self._build_ui()
        self._bind_editor_keys()
        self._load_selected_preset()
        self.refresh_devices()
        self._update_command_preview()
        self._sync_hotkeys()
        self._sync_temp_hud()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Item 6: Only pop up Setup Guide on startup if tools or an authorized phone aren't ready yet
        if self.presets_data.get("show_startup_guide", True):
            self.after(150, self._maybe_open_startup_guide)

    def _init_styles(self) -> None:
        style = ttk.Style(self)
        style.theme_use("clam")

        self.option_add("*TCombobox*Listbox.background", INPUT_BG)
        self.option_add("*TCombobox*Listbox.foreground", FG)
        self.option_add("*TCombobox*Listbox.selectBackground", ACCENT)
        self.option_add("*TCombobox*Listbox.selectForeground", "#ffffff")

        style.configure(".", background=BG, foreground=FG, font=("Segoe UI", 9))
        style.configure("Card.TFrame", background=CARD)
        style.configure("Tab.TFrame", background=BG)
        style.configure("Card.TLabel", background=CARD, foreground=FG)
        style.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=("Segoe UI", 9))
        style.configure("Header.TLabel", background=BG, foreground=FG, font=("Segoe UI", 13, "bold"))
        style.configure("Section.TLabel", background=CARD, foreground="#93c5fd", font=("Segoe UI", 9, "bold"))
        style.configure("TCheckbutton", background=CARD, foreground=FG)
        style.map("TCheckbutton", background=[("active", CARD)], foreground=[("active", FG)])

        style.configure("TNotebook", background=BG, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=BTN_BG,
            foreground=MUTED,
            padding=[14, 6],
            font=("Segoe UI", 9, "bold"),
            borderwidth=0,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", ACCENT), ("active", "#363c4a")],
            foreground=[("selected", "#ffffff"), ("active", FG)],
        )

        style.configure(
            "TCombobox",
            fieldbackground=INPUT_BG,
            background=BTN_BG,
            foreground=FG,
            arrowcolor=FG,
            bordercolor="#363c4a",
            lightcolor=INPUT_BG,
            darkcolor=INPUT_BG,
            insertcolor=FG,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", INPUT_BG), ("disabled", "#181b22"), ("!disabled", INPUT_BG)],
            background=[("readonly", BTN_BG), ("active", "#363c4a")],
            foreground=[("readonly", FG), ("disabled", MUTED), ("!disabled", FG)],
            selectbackground=[("readonly", INPUT_BG)],
            selectforeground=[("readonly", FG)],
            arrowcolor=[("readonly", FG), ("!disabled", FG)],
        )

        style.configure(
            "TEntry",
            fieldbackground=INPUT_BG,
            foreground=FG,
            insertcolor=FG,
            bordercolor="#363c4a",
        )

    def _init_vars(self) -> None:
        # Recorder vars
        self.var_device = tk.StringVar(value="")
        self.var_preset = tk.StringVar(value=self.presets_data.get("default_preset", "landscape_hq_usb"))
        self.var_preset_label = tk.StringVar(value="")
        self._preset_label_to_key: Dict[str, str] = {}
        self.var_preset_hint = tk.StringVar(value="")
        self.var_opt_label = tk.StringVar(value=OPT_LABELS["off"])
        self.var_max_size = tk.StringVar(value="1920")
        self.var_fps = tk.StringVar(value="60")
        self.var_bitrate = tk.IntVar(value=16)
        self.var_vcodec = tk.StringVar(value="h264")
        self.var_video_encoder = tk.StringVar(value=self.presets_data.get("preferred_hw_encoder", ""))
        self.var_bitrate_mode_label = tk.StringVar(value=BITRATE_MODE_LABELS[1])
        self.var_iframe = tk.StringVar(value="1")
        self.var_orient = tk.StringVar(value="@270")
        self.var_container = tk.StringVar(value="mkv")
        self.var_remux = tk.BooleanVar(value=True)
        self.var_auto_reconnect = tk.BooleanVar(value=True)
        self.var_low_lag_record_only = tk.BooleanVar(value=False)
        self.var_upscale_720p = tk.BooleanVar(value=False)
        self.var_saved_router_ip = tk.StringVar(value=self.presets_data.get("saved_router_ip", ""))
        self.var_audio = tk.BooleanVar(value=True)
        self.var_audio_dup = tk.BooleanVar(value=False)
        self.var_acodec = tk.StringVar(value="auto")
        self.var_abitrate = tk.StringVar(value="192")
        self.var_headless = tk.BooleanVar(value=True)
        self.var_screen_off = tk.BooleanVar(value=False)
        self.var_stay_awake = tk.BooleanVar(value=True)
        self.var_gdrive_move = tk.BooleanVar(value=False)
        self.var_gdrive_remote = tk.StringVar(
            value=self.presets_data.get("gdrive_remote", "gdrive:JobertRec")
        )
        default_out = str((BASE_DIR / self.presets_data.get("output_dir", "recordings")).resolve())
        self.var_out_dir = tk.StringVar(value=default_out)
        self.var_status = tk.StringVar(value="Idle — Ready (F9 Start/Stop)")

        # Studio Options
        self.var_hotkeys_beep = tk.BooleanVar(value=bool(self.presets_data.get("enable_hotkeys_beep", True)))
        self.var_show_temp_hud = tk.BooleanVar(value=bool(self.presets_data.get("show_temp_hud_laptop", False)))
        self.var_highlight_sec = tk.StringVar(value="30")
        self.var_replay_only = tk.BooleanVar(value=False)
        self.var_record_mic = tk.BooleanVar(value=False)
        self.var_mic_device = tk.StringVar(value="")
        self.var_mic_mode_label = tk.StringVar(value=MIC_MODE_LABELS["mix"])

        # Lossless Trimmer vars (no vertical/9:16 crop or re-encode FX)
        self.var_ed_input = tk.StringVar(value="")
        self.var_ed_output = tk.StringVar(value="")
        self.var_ed_merge_segs = tk.BooleanVar(value=True)
        self.var_ed_timecode = tk.StringVar(value="Playhead: 00:00:00.00  |  Segments: 0")
        self.var_ed_mode_badge = tk.StringVar(value="Mode: Lossless Instant Cut (0% quality loss)")
        self.var_ed_status = tk.StringVar(value="Load a video or click 'Load Last Rec'")

        for var in (
            self.var_device,
            self.var_opt_label,
            self.var_max_size,
            self.var_fps,
            self.var_bitrate,
            self.var_vcodec,
            self.var_video_encoder,
            self.var_bitrate_mode_label,
            self.var_iframe,
            self.var_orient,
            self.var_container,
            self.var_remux,
            self.var_auto_reconnect,
            self.var_low_lag_record_only,
            self.var_upscale_720p,
            self.var_audio,
            self.var_audio_dup,
            self.var_acodec,
            self.var_abitrate,
            self.var_headless,
            self.var_screen_off,
            self.var_stay_awake,
            self.var_gdrive_move,
            self.var_gdrive_remote,
            self.var_out_dir,
            self.var_replay_only,
            self.var_record_mic,
            self.var_mic_device,
            self.var_mic_mode_label,
        ):
            var.trace_add("write", lambda *_: self._update_command_preview())

    def _build_ui(self) -> None:
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=14, pady=(10, 4))
        ttk.Label(top, text="JobertRec v3.3 Studio", style="Header.TLabel").pack(side="left")

        self.lbl_device_badge = tk.Label(
            top, text="Checking USB...", bg=INPUT_BG, fg=WARN, padx=10, pady=3, font=("Segoe UI", 9, "bold")
        )
        self.lbl_device_badge.pack(side="right")

        self.lbl_temp_hud = tk.Label(
            top,
            text="Phone: --% | --.-°C",
            bg=INPUT_BG,
            fg=SUCCESS,
            padx=10,
            pady=3,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
        )
        self.lbl_temp_hud.bind("<Button-1>", lambda *_: self._fetch_phone_temp_once())

        tk.Button(
            top,
            text="? Setup Guide",
            command=self._open_startup_guide,
            bg=BTN_BG,
            fg=FG,
            font=("Segoe UI", 9),
            relief="flat",
            padx=9,
            pady=3,
            cursor="hand2",
        ).pack(side="right", padx=(0, 6))

        tk.Button(
            top,
            text="+ Desktop Shortcut",
            command=self._create_shortcut_clicked,
            bg=BTN_BG,
            fg=FG,
            font=("Segoe UI", 9),
            relief="flat",
            padx=9,
            pady=3,
            cursor="hand2",
        ).pack(side="right", padx=(0, 6))

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=12, pady=(4, 10))

        self.tab_recorder = ttk.Frame(self.notebook, style="Tab.TFrame")
        self.tab_editor = ttk.Frame(self.notebook, style="Tab.TFrame")
        self.notebook.add(self.tab_recorder, text="  Recorder  ")
        self.notebook.add(self.tab_editor, text="  Lossless Trimmer  ")

        self._build_recorder_tab(self.tab_recorder)
        self._build_editor_tab(self.tab_editor)

    def _bind_editor_keys(self) -> None:
        def _on_key(event: tk.Event) -> None:
            # Ignore typing inside Entry widgets or when not on Editor tab
            if self.notebook.index("current") != 1:
                return
            if isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text)):
                return
            k = (event.keysym or "").lower()
            if k == "i":
                self._ed_set_seg_start()
            elif k == "o":
                self._ed_set_seg_end()
            elif k == "s":
                self._ed_split_segment()
            elif k == "left":
                self._ed_nudge(-1.0)
            elif k == "right":
                self._ed_nudge(1.0)
            elif k == "space":
                self._ed_play_ffplay()

        self.bind_all("<Key>", _on_key)

    def _build_recorder_tab(self, parent: ttk.Frame) -> None:
        pad = {"padx": 6, "pady": 4}

        dev_card = ttk.Frame(parent, style="Card.TFrame", padding=8)
        dev_card.pack(fill="x", **pad)
        ttk.Label(dev_card, text="Phone:", style="Card.TLabel").pack(side="left")
        self.cmb_device = ttk.Combobox(dev_card, textvariable=self.var_device, state="readonly", width=42)
        self.cmb_device.pack(side="left", padx=8, fill="x", expand=True)
        tk.Button(
            dev_card, text="Refresh", command=self.refresh_devices, bg=BTN_BG, fg=FG, relief="flat", padx=10
        ).pack(side="left", padx=(0, 6))
        # Single unified multi-option Connect button (replaces separate wireless + USB->Wi-Fi buttons)
        self.btn_connect_menu = tk.Menubutton(
            dev_card,
            text="Wireless / Connect ▾",
            bg="#2563eb",
            fg="#ffffff",
            activebackground="#1d4ed8",
            activeforeground="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=4,
            cursor="hand2",
            direction="below",
        )
        self.connect_menu = tk.Menu(
            self.btn_connect_menu,
            tearoff=0,
            bg=CARD,
            fg=FG,
            activebackground=ACCENT,
            activeforeground="#ffffff",
            font=("Segoe UI", 9),
            postcommand=self._refresh_connect_menu_labels,
        )
        self.connect_menu.add_command(
            label="Auto Connect Wireless (No IP Needed)",
            command=self._smart_auto_connect_clicked,
        )
        self.connect_menu.add_command(
            label="Switch USB -> Wireless (Cable Plugged In)",
            command=self._switch_to_wifi_clicked,
        )
        self.connect_menu.add_separator()
        self.connect_menu.add_command(
            label="Connect Phone Hotspot (Offline)",
            command=self._connect_hotspot_only_clicked,
        )
        self.connect_menu.add_command(
            label="Disconnect Wireless ADB",
            command=self._disconnect_wireless_clicked,
        )
        self.connect_menu.add_separator()
        self.connect_menu.add_command(
            label="Advanced: Set IP Manually...",
            command=self._prompt_router_ip,
        )
        self.btn_connect_menu.configure(menu=self.connect_menu)
        self.btn_connect_menu.pack(side="left")

        # Subtle Thermal Threshold Warning Banner (hidden unless warm/hot)
        self.thermal_banner = tk.Frame(parent, bg="#3b2f13", padx=10, pady=5)
        self.lbl_thermal_warn = tk.Label(
            self.thermal_banner,
            text="",
            bg="#3b2f13",
            fg="#fde68a",
            font=("Segoe UI", 9, "bold"),
            anchor="w",
        )
        self.lbl_thermal_warn.pack(side="left", fill="x", expand=True)
        tk.Button(
            self.thermal_banner,
            text="Switch to Cool (-m 1280)",
            command=self._switch_to_cool_preset,
            bg=WARN,
            fg="#111827",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padx=8,
            pady=2,
            cursor="hand2",
        ).pack(side="right", padx=(8, 0))
        tk.Button(
            self.thermal_banner,
            text="Dismiss",
            command=lambda: self.thermal_banner.pack_forget(),
            bg="#57441b",
            fg="#fef3c7",
            font=("Segoe UI", 8),
            relief="flat",
            padx=6,
            pady=2,
            cursor="hand2",
        ).pack(side="right")

        preset_card = ttk.Frame(parent, style="Card.TFrame", padding=8)
        preset_card.pack(fill="x", **pad)
        p_top = tk.Frame(preset_card, bg=CARD)
        p_top.pack(fill="x")
        ttk.Label(p_top, text="Quality Preset:", style="Card.TLabel").pack(side="left")
        self.cmb_preset = ttk.Combobox(
            p_top,
            textvariable=self.var_preset_label,
            values=[],
            state="readonly",
            width=36,
        )
        self.cmb_preset.pack(side="left", padx=6)
        self.cmb_preset.bind("<<ComboboxSelected>>", lambda *_: self._on_preset_label_selected())
        tk.Button(
            p_top, text="Save Preset", command=self._save_current_preset, bg=BTN_BG, fg=FG, relief="flat", padx=9
        ).pack(side="left", padx=(2, 14))

        ttk.Label(p_top, text="Mode:", style="Card.TLabel").pack(side="left")
        self.cmb_opt = ttk.Combobox(
            p_top,
            textvariable=self.var_opt_label,
            values=list(OPT_LABELS.values()),
            state="readonly",
            width=34,
        )
        self.cmb_opt.pack(side="left", padx=(6, 0), fill="x", expand=True)
        self.cmb_opt.bind("<<ComboboxSelected>>", lambda *_: self._on_optimization_mode_changed())
        ttk.Label(preset_card, textvariable=self.var_preset_hint, style="Muted.TLabel").pack(anchor="w", pady=(4, 0))
        self._refresh_preset_dropdown()

        grid_card = ttk.Frame(parent, style="Card.TFrame", padding=10)
        grid_card.pack(fill="x", **pad)
        grid_card.columnconfigure(1, weight=1)
        grid_card.columnconfigure(3, weight=1)

        ttk.Label(grid_card, text="Max Size (0=Native):", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Combobox(
            grid_card, textvariable=self.var_max_size, values=["0", "1920", "1600", "1280", "720"], width=14
        ).grid(row=0, column=1, sticky="w", padx=8)

        ttk.Label(grid_card, text="Max FPS:", style="Card.TLabel").grid(row=0, column=2, sticky="w", pady=3)
        ttk.Combobox(
            grid_card, textvariable=self.var_fps, values=["30", "60", "90", "120"], width=14
        ).grid(row=0, column=3, sticky="w", padx=8)

        ttk.Label(grid_card, text="Video Bitrate (Mbps):", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=4)
        br_frame = tk.Frame(grid_card, bg=CARD)
        br_frame.grid(row=1, column=1, columnspan=3, sticky="ew", padx=8)
        tk.Scale(
            br_frame,
            from_=4,
            to=50,
            orient="horizontal",
            variable=self.var_bitrate,
            bg=CARD,
            fg=FG,
            troughcolor=BTN_BG,
            highlightthickness=0,
            length=340,
        ).pack(side="left", fill="x", expand=True)
        ttk.Label(br_frame, textvariable=self.var_bitrate, style="Card.TLabel", width=3).pack(side="left", padx=(8, 0))
        ttk.Label(br_frame, text="Mbps", style="Muted.TLabel").pack(side="left", padx=(2, 4))

        ttk.Label(grid_card, text="Video Codec:", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=3)
        ttk.Combobox(
            grid_card, textvariable=self.var_vcodec, values=["h264", "h265", "av1"], state="readonly", width=14
        ).grid(row=2, column=1, sticky="w", padx=8)

        ttk.Label(grid_card, text="Orientation Lock:", style="Card.TLabel").grid(row=2, column=2, sticky="w", pady=3)
        ttk.Combobox(
            grid_card, textvariable=self.var_orient, values=["@270", "@90", "@0", "auto"], state="readonly", width=14
        ).grid(row=2, column=3, sticky="w", padx=8)

        ttk.Label(grid_card, text="Container:", style="Card.TLabel").grid(row=3, column=0, sticky="w", pady=3)
        ttk.Combobox(
            grid_card, textvariable=self.var_container, values=["mkv", "mp4"], state="readonly", width=14
        ).grid(row=3, column=1, sticky="w", padx=8)

        ttk.Label(grid_card, text="Keyframe Interval (s):", style="Card.TLabel").grid(row=3, column=2, sticky="w", pady=3)
        ttk.Combobox(
            grid_card, textvariable=self.var_iframe, values=["0", "1", "2", "5"], width=14
        ).grid(row=3, column=3, sticky="w", padx=8)

        ttk.Label(grid_card, text="Audio Codec:", style="Card.TLabel").grid(row=4, column=0, sticky="w", pady=3)
        ttk.Combobox(
            grid_card, textvariable=self.var_acodec, values=["auto", "opus", "aac", "flac"], state="readonly", width=14
        ).grid(row=4, column=1, sticky="w", padx=8)

        ttk.Label(grid_card, text="Audio Bitrate (kbps):", style="Card.TLabel").grid(row=4, column=2, sticky="w", pady=3)
        ttk.Combobox(
            grid_card, textvariable=self.var_abitrate, values=["128", "192", "256", "320"], width=14
        ).grid(row=4, column=3, sticky="w", padx=8)

        chk_frame = tk.Frame(grid_card, bg=CARD)
        chk_frame.grid(row=5, column=0, columnspan=4, sticky="w", pady=(6, 1))
        ttk.Checkbutton(chk_frame, text="No Preview Window (Saves Battery/CPU)", variable=self.var_headless).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(chk_frame, text="Convert to MP4 When Done", variable=self.var_remux).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(chk_frame, text="Auto-Reconnect on Drop", variable=self.var_auto_reconnect).pack(side="left")

        chk_frame2 = tk.Frame(grid_card, bg=CARD)
        chk_frame2.grid(row=6, column=0, columnspan=4, sticky="w", pady=(1, 1))
        ttk.Checkbutton(chk_frame2, text="Record Game Sound", variable=self.var_audio).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(chk_frame2, text="Hear Game on Phone Too", variable=self.var_audio_dup).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(chk_frame2, text="Keep Screen Awake", variable=self.var_stay_awake).pack(side="left")

        chk_frame3 = tk.Frame(grid_card, bg=CARD)
        chk_frame3.grid(row=7, column=0, columnspan=4, sticky="w", pady=(2, 1))
        ttk.Checkbutton(
            chk_frame3,
            text="Low-Lag Mode (Record Only)",
            variable=self.var_low_lag_record_only,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            chk_frame3,
            text="Upscale 720p -> 1080p Landscape (Fast)",
            variable=self.var_upscale_720p,
        ).pack(side="left")

        # Collapsible Advanced Section (Router IP, Bitrate Mode, HW Encoder Selector)
        adv_toggle_row = tk.Frame(grid_card, bg=CARD)
        adv_toggle_row.grid(row=8, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.btn_adv_toggle = tk.Button(
            adv_toggle_row,
            text="▸ Advanced (5 GHz Router IP, HW Encoder & Bitrate Mode)",
            command=self._toggle_advanced_panel,
            bg=BTN_BG,
            fg="#93c5fd",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padx=8,
            pady=2,
            cursor="hand2",
        )
        self.btn_adv_toggle.pack(side="left")

        self.adv_panel = tk.Frame(grid_card, bg="#181b22", padx=10, pady=8)
        adv_r1 = tk.Frame(self.adv_panel, bg="#181b22")
        adv_r1.pack(fill="x", pady=(0, 5))
        tk.Label(adv_r1, text="Saved 5 GHz Router IP:", bg="#181b22", fg=FG, font=("Segoe UI", 9)).pack(side="left")
        ttk.Entry(adv_r1, textvariable=self.var_saved_router_ip, width=20).pack(side="left", padx=6)
        tk.Button(
            adv_r1,
            text="Save IP",
            command=self._save_router_ip,
            bg=BTN_BG,
            fg=FG,
            relief="flat",
            padx=8,
            cursor="hand2",
        ).pack(side="left", padx=(0, 16))
        tk.Label(adv_r1, text="Bitrate Mode:", bg="#181b22", fg=FG, font=("Segoe UI", 9)).pack(side="left")
        ttk.Combobox(
            adv_r1,
            textvariable=self.var_bitrate_mode_label,
            values=list(BITRATE_MODE_LABELS.values()),
            state="readonly",
            width=26,
        ).pack(side="left", padx=6)

        adv_r2 = tk.Frame(self.adv_panel, bg="#181b22")
        adv_r2.pack(fill="x")
        tk.Label(adv_r2, text="HW Video Encoder:", bg="#181b22", fg=FG, font=("Segoe UI", 9)).pack(side="left")
        self.cmb_encoder = ttk.Combobox(
            adv_r2, textvariable=self.var_video_encoder, values=[], width=32
        )
        self.cmb_encoder.pack(side="left", padx=6)
        self.btn_detect_enc = tk.Button(
            adv_r2,
            text="Detect Encoders",
            command=self._detect_encoders_clicked,
            bg="#0f766e",
            fg="#ffffff",
            font=("Segoe UI", 8, "bold"),
            relief="flat",
            padx=9,
            pady=2,
            cursor="hand2",
        )
        self.btn_detect_enc.pack(side="left", padx=(0, 6))
        tk.Button(
            adv_r2,
            text="Auto (Clear)",
            command=lambda: self.var_video_encoder.set(""),
            bg=BTN_BG,
            fg=MUTED,
            font=("Segoe UI", 8),
            relief="flat",
            padx=7,
            pady=2,
            cursor="hand2",
        ).pack(side="left")
        self.lbl_enc_hint = tk.Label(
            adv_r2,
            text="(Avoids software fallback like c2.android.avc.encoder)",
            bg="#181b22",
            fg=MUTED,
            font=("Segoe UI", 8),
        )
        self.lbl_enc_hint.pack(side="left", padx=(8, 0))

        # Command Preview tucked cleanly inside Advanced drawer
        tk.Label(
            self.adv_panel,
            text="Command Preview (scrcpy flags):",
            bg="#181b22",
            fg=MUTED,
            font=("Segoe UI", 8),
        ).pack(anchor="w", pady=(6, 0))
        self.txt_cmd = tk.Text(
            self.adv_panel, height=2, bg="#101216", fg="#7dd3fc", font=("Consolas", 8), relief="flat", wrap="word"
        )
        self.txt_cmd.pack(fill="x", pady=(2, 0))
        self.txt_cmd.configure(state="disabled")

        studio_card = ttk.Frame(parent, style="Card.TFrame", padding=9)
        studio_card.pack(fill="x", **pad)
        ttk.Label(studio_card, text="Studio Options (Laptop UI & Mic)", style="Section.TLabel").pack(anchor="w", pady=(0, 4))

        row_opt1 = tk.Frame(studio_card, bg=CARD)
        row_opt1.pack(fill="x", pady=(0, 4))
        ttk.Checkbutton(
            row_opt1,
            text="Global Hotkeys (F9 Rec / F10 Highlight) + Beep",
            variable=self.var_hotkeys_beep,
            command=self._sync_hotkeys,
        ).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(
            row_opt1,
            text="Show Phone Temp & Battery HUD (Laptop UI Only)",
            variable=self.var_show_temp_hud,
            command=self._sync_temp_hud,
        ).pack(side="left", padx=(0, 16))
        ttk.Checkbutton(
            row_opt1,
            text="Replay Buffer Only (Keep Highlights, Delete Raw)",
            variable=self.var_replay_only,
        ).pack(side="left")

        row_mic = tk.Frame(studio_card, bg=CARD)
        row_mic.pack(fill="x")
        ttk.Checkbutton(row_mic, text="Record Laptop Mic:", variable=self.var_record_mic).pack(side="left")
        self.cmb_mic = ttk.Combobox(row_mic, textvariable=self.var_mic_device, width=32)
        self.cmb_mic.pack(side="left", padx=6, fill="x", expand=True)
        tk.Button(
            row_mic, text="Scan Mics", command=self._scan_mics, bg=BTN_BG, fg=FG, relief="flat", padx=9
        ).pack(side="left", padx=(0, 8))
        ttk.Combobox(
            row_mic,
            textvariable=self.var_mic_mode_label,
            values=list(MIC_MODE_LABELS.values()),
            state="readonly",
            width=26,
        ).pack(side="left")

        out_card = ttk.Frame(parent, style="Card.TFrame", padding=8)
        out_card.pack(fill="x", **pad)

        row_local = tk.Frame(out_card, bg=CARD)
        row_local.pack(fill="x", pady=(0, 5))
        ttk.Label(row_local, text="Temp / Save To:", style="Card.TLabel").pack(side="left")
        ttk.Entry(row_local, textvariable=self.var_out_dir).pack(side="left", padx=8, fill="x", expand=True)
        tk.Button(row_local, text="Browse...", command=self._choose_out_dir, bg=BTN_BG, fg=FG, relief="flat", padx=9).pack(side="left", padx=(0, 6))
        tk.Button(row_local, text="Open Folder", command=self._open_out_dir, bg=BTN_BG, fg=FG, relief="flat", padx=9).pack(side="left")

        row_cloud = tk.Frame(out_card, bg=CARD)
        row_cloud.pack(fill="x")
        ttk.Checkbutton(
            row_cloud,
            text="Use Google Drive Only (Auto-Move & Delete Local Copy — 0 MB on PC)",
            variable=self.var_gdrive_move,
        ).pack(side="left", padx=(0, 10))
        ttk.Entry(row_cloud, textvariable=self.var_gdrive_remote, width=22).pack(side="left", fill="x", expand=True)
        tk.Button(
            row_cloud,
            text="Setup GDrive",
            command=self._launch_gdrive_setup,
            bg="#2563eb",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=10,
            cursor="hand2",
        ).pack(side="left", padx=(8, 4))
        self.btn_upload_all = tk.Button(
            row_cloud,
            text="Upload / Flush Queue",
            command=self._upload_existing_clips,
            bg=BTN_BG,
            fg=FG,
            font=("Segoe UI", 9),
            relief="flat",
            padx=8,
            cursor="hand2",
        )
        self.btn_upload_all.pack(side="left", padx=(0, 4))
        tk.Button(
            row_cloud,
            text="Open GDrive",
            command=self._open_gdrive_folder,
            bg=BTN_BG,
            fg=FG,
            font=("Segoe UI", 9),
            relief="flat",
            padx=8,
            cursor="hand2",
        ).pack(side="left")

        act = tk.Frame(parent, bg=BG)
        act.pack(fill="x", padx=6, pady=6)
        self.btn_record = tk.Button(
            act,
            text="Start Recording (F9)",
            command=self._toggle_recording,
            bg=ACCENT,
            fg="#ffffff",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=18,
            pady=7,
            cursor="hand2",
        )
        self.btn_record.pack(side="left")

        self.btn_highlight = tk.Button(
            act,
            text="Save Highlight (F10)",
            command=self._save_highlight_clicked,
            bg="#7c3aed",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=12,
            pady=7,
            cursor="hand2",
            state="disabled",
        )
        self.btn_highlight.pack(side="left", padx=(10, 4))
        ttk.Combobox(
            act, textvariable=self.var_highlight_sec, values=["15", "30", "60", "90"], state="readonly", width=5
        ).pack(side="left")
        tk.Label(act, text="sec", bg=BG, fg=MUTED, font=("Segoe UI", 9)).pack(side="left", padx=(3, 12))

        ttk.Label(act, textvariable=self.var_status, style="Header.TLabel").pack(side="left")

        log_card = ttk.Frame(parent, style="Card.TFrame", padding=7)
        log_card.pack(fill="both", expand=True, padx=6, pady=(3, 4))
        ttk.Label(log_card, text="Live Log:", style="Muted.TLabel").pack(anchor="w")
        self.txt_log = tk.Text(
            log_card, height=6, bg="#0d0f13", fg="#cbd5e1", font=("Consolas", 9), relief="flat", wrap="word"
        )
        self.txt_log.pack(fill="both", expand=True, pady=(3, 0))
        self.txt_log.configure(state="disabled")

    # ---- Tab 2: LosslessCut-Style Editor (Matching JobertRec Dark Theme) ----

    def _build_editor_tab(self, parent: ttk.Frame) -> None:
        # Top File Bar
        top_bar = ttk.Frame(parent, style="Card.TFrame", padding=8)
        top_bar.pack(fill="x", padx=6, pady=(6, 4))
        ttk.Label(top_bar, text="Video:", style="Card.TLabel").pack(side="left")
        ttk.Entry(top_bar, textvariable=self.var_ed_input).pack(side="left", padx=6, fill="x", expand=True)
        tk.Button(
            top_bar, text="Open Video...", command=self._ed_browse_input, bg=BTN_BG, fg=FG, relief="flat", padx=10, cursor="hand2"
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            top_bar,
            text="Load Last Rec",
            command=self._ed_load_last_recording,
            bg="#0f766e",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=10,
            cursor="hand2",
        ).pack(side="left", padx=(0, 6))
        tk.Button(
            top_bar, text="Save As...", command=self._ed_browse_output, bg=BTN_BG, fg=FG, relief="flat", padx=9, cursor="hand2"
        ).pack(side="left")

        # 2-Column LosslessCut Workspace
        body = tk.Frame(parent, bg=BG)
        body.pack(fill="both", expand=True, padx=6, pady=4)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        # LEFT PANE: Live Preview Stage + Waveform Multi-Segment Timeline + Cut Toolbar + Log
        left = tk.Frame(body, bg=BG)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        stage_card = ttk.Frame(left, style="Card.TFrame", padding=8)
        stage_card.pack(fill="x", pady=(0, 6))

        self.ed_canvas = tk.Canvas(
            stage_card, width=560, height=315, bg="#0a0c10", highlightthickness=1, highlightbackground="#303644"
        )
        self.ed_canvas.pack(anchor="center")
        self.ed_canvas.create_text(
            280,
            157,
            text="LosslessCut-Style Editor (JobertRec Theme)\nClick 'Open Video...' or 'Load Last Rec' to start",
            fill=MUTED,
            font=("Segoe UI", 11),
            justify="center",
        )

        # Waveform + Multi-Segment Interactive Timeline
        tl_wrap = tk.Frame(stage_card, bg=CARD)
        tl_wrap.pack(fill="x", pady=(8, 2))
        self.ed_timeline = tk.Canvas(
            tl_wrap, height=56, bg="#101218", highlightthickness=1, highlightbackground="#363c4a", cursor="sb_h_double_arrow"
        )
        self.ed_timeline.pack(fill="x")
        self.ed_timeline.bind("<Button-1>", self._ed_timeline_drag)
        self.ed_timeline.bind("<B1-Motion>", self._ed_timeline_drag)
        self.ed_timeline.bind("<Configure>", lambda *_: self._ed_draw_timeline())

        ttk.Label(stage_card, textvariable=self.var_ed_timecode, style="Muted.TLabel").pack(anchor="w", pady=(3, 4))

        # Transport Row
        tr_row = tk.Frame(stage_card, bg=CARD)
        tr_row.pack(fill="x", pady=(2, 4))
        for txt, delta in (("<< -5s", -5.0), ("< -1s", -1.0), ("-0.1s", -0.1)):
            tk.Button(
                tr_row, text=txt, command=lambda d=delta: self._ed_nudge(d), bg=BTN_BG, fg=FG, relief="flat", padx=7, cursor="hand2"
            ).pack(side="left", padx=(0, 4))

        tk.Button(
            tr_row,
            text="▶ Preview (Space)",
            command=self._ed_play_ffplay,
            bg="#16a34a",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=11,
            cursor="hand2",
        ).pack(side="left", padx=(2, 6))

        for txt, delta in (("+0.1s", 0.1), ("+1s >", 1.0), ("+5s >>", 5.0)):
            tk.Button(
                tr_row, text=txt, command=lambda d=delta: self._ed_nudge(d), bg=BTN_BG, fg=FG, relief="flat", padx=7, cursor="hand2"
            ).pack(side="left", padx=(0, 4))

        tk.Button(
            tr_row,
            text="Snapshot PNG",
            command=self._ed_capture_snapshot,
            bg="#475569",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=9,
            cursor="hand2",
        ).pack(side="right")

        # LosslessCut Segment Cut Toolbar
        cut_row = tk.Frame(stage_card, bg=CARD)
        cut_row.pack(fill="x", pady=(2, 0))
        tk.Button(
            cut_row, text="[ Start (I)", command=self._ed_set_seg_start, bg="#2563eb", fg="#ffffff", font=("Segoe UI", 9, "bold"), relief="flat", padx=9, cursor="hand2"
        ).pack(side="left", padx=(0, 4))
        tk.Button(
            cut_row, text="End (O) ]", command=self._ed_set_seg_end, bg="#2563eb", fg="#ffffff", font=("Segoe UI", 9, "bold"), relief="flat", padx=9, cursor="hand2"
        ).pack(side="left", padx=(0, 4))
        tk.Button(
            cut_row, text="Split (S)", command=self._ed_split_segment, bg="#7c3aed", fg="#ffffff", font=("Segoe UI", 9, "bold"), relief="flat", padx=9, cursor="hand2"
        ).pack(side="left", padx=(0, 4))
        tk.Button(
            cut_row, text="+ Add Seg", command=self._ed_add_segment, bg="#0f766e", fg="#ffffff", font=("Segoe UI", 9, "bold"), relief="flat", padx=9, cursor="hand2"
        ).pack(side="left", padx=(0, 4))
        tk.Button(
            cut_row, text="Del Seg", command=self._ed_delete_segment, bg=BTN_BG, fg=DANGER, font=("Segoe UI", 9, "bold"), relief="flat", padx=8, cursor="hand2"
        ).pack(side="left", padx=(0, 4))
        tk.Button(
            cut_row, text="Auto-Trim 2s", command=self._ed_auto_trim_2s, bg=BTN_BG, fg=FG, relief="flat", padx=8, cursor="hand2"
        ).pack(side="left")

        # Editor Log
        log_card = ttk.Frame(left, style="Card.TFrame", padding=7)
        log_card.pack(fill="both", expand=True)
        ttk.Label(log_card, text="Editor Log:", style="Muted.TLabel").pack(anchor="w")
        self.txt_ed_log = tk.Text(
            log_card, height=5, bg="#0d0f13", fg="#cbd5e1", font=("Consolas", 9), relief="flat", wrap="word"
        )
        self.txt_ed_log.pack(fill="both", expand=True, pady=(3, 0))
        self.txt_ed_log.configure(state="disabled")

        # RIGHT PANE: Compact Sub-Tabs (Cuts & Tracks | Crop, Rotate & Tone | Merge Clips) + Export Card
        right = tk.Frame(body, bg=BG)
        right.grid(row=0, column=1, sticky="nsew")

        self.ed_subtabs = ttk.Notebook(right)
        self.ed_subtabs.pack(fill="both", expand=True, pady=(0, 6))

        sub_cuts = ttk.Frame(self.ed_subtabs, style="Card.TFrame", padding=8)
        sub_clips = ttk.Frame(self.ed_subtabs, style="Card.TFrame", padding=8)
        self.ed_subtabs.add(sub_cuts, text="Cuts & Tracks")
        self.ed_subtabs.add(sub_clips, text="Merge Clips")

        # --- Sub-Tab 1: LosslessCut Segments & Tracks ---
        ttk.Label(sub_cuts, text="Cut Segments (Click to Select / Jump)", style="Section.TLabel").pack(anchor="w", pady=(0, 4))
        self.lst_segments = tk.Listbox(
            sub_cuts,
            height=9,
            bg="#101216",
            fg=FG,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            relief="flat",
            font=("Consolas", 9),
        )
        self.lst_segments.pack(fill="x", pady=(0, 6))
        self.lst_segments.bind("<<ListboxSelect>>", self._ed_on_segment_selected)

        ttk.Checkbutton(
            sub_cuts,
            text="Merge All Segments into 1 Video (Uncheck = Separate Files)",
            variable=self.var_ed_merge_segs,
        ).pack(anchor="w", pady=(0, 8))

        ttk.Label(sub_cuts, text="Tracks / Streams (Lossless Toggle)", style="Section.TLabel").pack(anchor="w", pady=(2, 4))
        self.tracks_frame = tk.Frame(sub_cuts, bg=CARD)
        self.tracks_frame.pack(fill="both", expand=True)
        ttk.Label(self.tracks_frame, text="Open a video to inspect video/audio tracks.", style="Muted.TLabel").pack(anchor="w")

        # --- Sub-Tab 2: Lossless Clip Concat ---
        ttk.Label(sub_clips, text="Append Additional Clips After Cut Output", style="Section.TLabel").pack(anchor="w", pady=(0, 5))
        self.lst_clips = tk.Listbox(
            sub_clips,
            height=9,
            bg="#101216",
            fg=FG,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            relief="flat",
            font=("Segoe UI", 9),
        )
        self.lst_clips.pack(fill="both", expand=True, pady=(0, 6))

        c_btns = tk.Frame(sub_clips, bg=CARD)
        c_btns.pack(fill="x")
        tk.Button(
            c_btns, text="+ Add Clip", command=self._ed_add_clip, bg="#0f766e", fg="#ffffff", font=("Segoe UI", 9, "bold"), relief="flat", padx=9, cursor="hand2"
        ).pack(side="left", padx=(0, 4))
        tk.Button(c_btns, text="Up", command=lambda: self._ed_move_clip(-1), bg=BTN_BG, fg=FG, relief="flat", padx=8, cursor="hand2").pack(side="left", padx=(0, 4))
        tk.Button(c_btns, text="Down", command=lambda: self._ed_move_clip(1), bg=BTN_BG, fg=FG, relief="flat", padx=8, cursor="hand2").pack(side="left", padx=(0, 4))
        tk.Button(c_btns, text="Remove", command=self._ed_remove_clip, bg=BTN_BG, fg=DANGER, relief="flat", padx=8, cursor="hand2").pack(side="left")

        # Export Card (Always Visible Below Right Sub-Tabs)
        exp_card = ttk.Frame(right, style="Card.TFrame", padding=9)
        exp_card.pack(fill="x")
        self.lbl_mode_badge = tk.Label(
            exp_card,
            textvariable=self.var_ed_mode_badge,
            bg=INPUT_BG,
            fg=SUCCESS,
            font=("Segoe UI", 9, "bold"),
            padx=8,
            pady=3,
            anchor="w",
        )
        self.lbl_mode_badge.pack(fill="x", pady=(0, 6))

        exp_btns = tk.Frame(exp_card, bg=CARD)
        exp_btns.pack(fill="x", pady=(0, 4))
        self.btn_ed_export = tk.Button(
            exp_btns,
            text="Export Lossless (-c copy)",
            command=self._ed_run_export,
            bg=ACCENT,
            fg="#ffffff",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=14,
            pady=6,
            cursor="hand2",
        )
        self.btn_ed_export.pack(side="left", padx=(0, 6))
        self.btn_ed_gdrive = tk.Button(
            exp_btns,
            text="Upload GDrive",
            command=self._ed_upload_gdrive,
            bg="#2563eb",
            fg="#ffffff",
            font=("Segoe UI", 9, "bold"),
            relief="flat",
            padx=10,
            pady=6,
            cursor="hand2",
        )
        self.btn_ed_gdrive.pack(side="left", padx=(0, 6))
        tk.Button(
            exp_btns, text="Reset Cuts", command=self._ed_reset_filters, bg=BTN_BG, fg=FG, relief="flat", padx=9, pady=6, cursor="hand2"
        ).pack(side="left")

        ttk.Label(exp_card, textvariable=self.var_ed_status, style="Muted.TLabel").pack(anchor="w")

    # ---- Hotkeys & Laptop-Only Temp HUD ----

    def _sync_hotkeys(self) -> None:
        enabled = bool(self.var_hotkeys_beep.get())
        self.presets_data["enable_hotkeys_beep"] = enabled
        try:
            save_presets(self.presets_data)
        except Exception:
            pass
        if enabled:
            self.hotkey_listener.start()
        else:
            self.hotkey_listener.stop()

    def _hotkey_f9_triggered(self) -> None:
        if self.var_hotkeys_beep.get():
            self._toggle_recording()

    def _hotkey_f10_triggered(self) -> None:
        if self.var_hotkeys_beep.get() and self.session and self.session.is_running:
            self._save_highlight_clicked()

    def _sync_temp_hud(self) -> None:
        show = bool(self.var_show_temp_hud.get())
        self.presets_data["show_temp_hud_laptop"] = show
        try:
            save_presets(self.presets_data)
        except Exception:
            pass
        if show:
            self.lbl_temp_hud.pack(side="right", padx=(0, 8))
            # Single check on enable; no continuous polling when idle!
            self._fetch_phone_temp_once()
        else:
            self.lbl_temp_hud.pack_forget()
            self.thermal_banner.pack_forget()
            if self._hud_poll_job:
                self.after_cancel(self._hud_poll_job)
                self._hud_poll_job = None

    def _fetch_phone_temp_once(self) -> None:
        if not self.var_show_temp_hud.get():
            return
        serial = self._selected_serial()

        def _worker() -> None:
            level, temp_c = get_phone_battery_info(serial)
            self.after(0, self._update_temp_hud_label, level, temp_c)

        threading.Thread(target=_worker, daemon=True).start()

    def _poll_phone_temp_hud(self) -> None:
        """Poll phone temperature only while recording is active (no idle polling)."""
        if not self.var_show_temp_hud.get():
            return
        if not (self.session and self.session.is_running):
            self._hud_poll_job = None
            return
        self._fetch_phone_temp_once()
        self._hud_poll_job = self.after(15000, self._poll_phone_temp_hud)

    def _update_temp_hud_label(self, level: Optional[int], temp_c: Optional[float]) -> None:
        if not self.var_show_temp_hud.get():
            return
        if level is None and temp_c is None:
            self.lbl_temp_hud.configure(text="Phone: --% | --.-°C", fg=MUTED)
            return
        lvl_str = f"{level}%" if level is not None else "--%"
        tmp_str = f"{temp_c:.1f}°C" if temp_c is not None else "--.-°C"
        if temp_c is not None and temp_c >= 41.0:
            self.lbl_temp_hud.configure(text=f"HOT! {lvl_str} | {tmp_str}", fg=DANGER)
            self.lbl_thermal_warn.configure(
                text=f"Phone is hot ({tmp_str}) — consider switching to the -m 1280 Cool / Wireless preset."
            )
            if not self.thermal_banner.winfo_ismapped():
                self.thermal_banner.pack(fill="x", padx=6, pady=(0, 3), after=self.btn_connect_menu.master)
        elif temp_c is not None and temp_c >= 39.0:
            self.lbl_temp_hud.configure(text=f"Warm {lvl_str} | {tmp_str}", fg=WARN)
            self.lbl_thermal_warn.configure(
                text=f"Phone warming up ({tmp_str}) — switch to -m 1280 Cool preset if capturing long sessions."
            )
            if not self.thermal_banner.winfo_ismapped():
                self.thermal_banner.pack(fill="x", padx=6, pady=(0, 3), after=self.btn_connect_menu.master)
        else:
            self.lbl_temp_hud.configure(text=f"Phone {lvl_str} | {tmp_str}", fg=SUCCESS)
            self.thermal_banner.pack_forget()

    def _switch_to_cool_preset(self) -> None:
        if "landscape_cool_wireless" in self.presets_data.get("presets", {}):
            self.var_preset.set("landscape_cool_wireless")
            self._load_selected_preset()
            self._log("Switched to Cool / Wireless preset (-m 1280, 60fps, 8M CBR) to reduce phone heat.")
        else:
            self.var_max_size.set("1280")
            self.var_bitrate.set(8)
            self.var_bitrate_mode_label.set(BITRATE_MODE_LABELS[2])
        self.thermal_banner.pack_forget()

    def _toggle_advanced_panel(self) -> None:
        self._advanced_open = not self._advanced_open
        if self._advanced_open:
            self.adv_panel.grid(row=9, column=0, columnspan=4, sticky="ew", pady=(4, 2))
            self.btn_adv_toggle.configure(text="▾ Advanced (5 GHz Router IP, HW Encoder & Bitrate Mode)")
        else:
            self.adv_panel.grid_forget()
            self.btn_adv_toggle.configure(text="▸ Advanced (5 GHz Router IP, HW Encoder & Bitrate Mode)")

    def _save_router_ip(self) -> None:
        ip = self.var_saved_router_ip.get().strip()
        self.presets_data["saved_router_ip"] = ip
        try:
            save_presets(self.presets_data)
            self._log(f"Saved 5 GHz Router IP: {ip or '(cleared)'}")
        except Exception as exc:
            self._log(f"Could not save Router IP: {exc}")

    def _detect_encoders_clicked(self) -> None:
        serial = self._selected_serial()
        self.btn_detect_enc.configure(state="disabled", text="Scanning...")
        self._log("Running scrcpy --list-encoders once...")

        def _worker() -> None:
            encoders, err = list_scrcpy_encoders(serial=serial)
            self.after(0, self._on_detect_encoders_done, encoders, err)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_detect_encoders_done(self, encoders: List[EncoderInfo], err: Optional[str]) -> None:
        self.btn_detect_enc.configure(state="normal", text="Detect Encoders")
        if err and not encoders:
            self._log(f"Encoder scan failed: {err}")
            self.lbl_enc_hint.configure(text="Scan failed (see Live Log)", fg=WARN)
            return
        self.encoders = encoders
        # Prefer hardware H.264/H.265 encoders first
        ordered = sorted(encoders, key=lambda e: (not e.is_hw, e.is_alias, e.codec != "h264", e.name))
        self.cmb_encoder["values"] = [e.name for e in ordered]
        best_hw = pick_best_hw_encoder(encoders, codec=self.var_vcodec.get() or "h264")
        if best_hw:
            self.var_video_encoder.set(best_hw)
            self.presets_data["preferred_hw_encoder"] = best_hw
            try:
                save_presets(self.presets_data)
            except Exception:
                pass
            self.lbl_enc_hint.configure(text=f"Locked HW encoder: {best_hw}", fg=SUCCESS)
            self._log(f"Detected {len(encoders)} encoders — locked hardware encoder: {best_hw}")
        else:
            self.lbl_enc_hint.configure(text="No HW encoder found for codec", fg=WARN)
            self._log(f"Detected {len(encoders)} encoders (no HW match for {self.var_vcodec.get()}).")

    def _set_connection_badge(self, state: str) -> None:
        text, color = CONN_BADGE_MAP.get(state, (state.upper(), MUTED))
        self.lbl_device_badge.configure(text=text, fg=color)

    def _refresh_connect_menu_labels(self) -> None:
        saved_ip = self.var_saved_router_ip.get().strip()
        adv_lbl = (
            f"Advanced: Set IP Manually ({saved_ip})..."
            if saved_ip
            else "Advanced: Set IP Manually..."
        )
        self.connect_menu.entryconfigure(6, label=adv_lbl)

    def _prompt_router_ip(self) -> None:
        current = self.var_saved_router_ip.get().strip()
        val = simpledialog.askstring(
            "Saved 5 GHz Router IP",
            "Enter your phone's IP on your home 5 GHz Wi-Fi (e.g. 192.168.1.5):",
            initialvalue=current,
            parent=self,
        )
        if val is not None:
            self.var_saved_router_ip.set(val.strip())
            self._save_router_ip()

    def _find_usb_serial(self) -> str:
        dev_str = self.var_device.get()
        for d in self.devices:
            if d.display_name == dev_str and not d.is_wifi:
                return d.serial
        usb_candidates = [d for d in self.devices if d.state == "device" and not d.is_wifi]
        return usb_candidates[0].serial if usb_candidates else ""

    def _set_connect_busy(self, busy: bool, label: str = "Connecting...") -> None:
        if busy:
            self.btn_connect_menu.configure(state="disabled", text=label)
        else:
            self.btn_connect_menu.configure(state="normal", text="Wireless / Connect ▾")

    def _smart_auto_connect_clicked(self) -> None:
        router_ip = self.var_saved_router_ip.get().strip()
        usb_serial = self._find_usb_serial()
        self._set_connect_busy(True, "Connecting...")
        self._log("Auto Connect Wireless: finding your phone automatically...")

        def _worker() -> None:
            # Fast path: if phone is plugged in via USB, auto-detect its Wi-Fi IP, open port 5555, and connect
            if usb_serial:
                ok_u, target_u, msg_u = switch_device_to_wifi(usb_serial)
                if ok_u and target_u:
                    self.after(0, self._on_wifi_switch_done, True, target_u, msg_u)
                    return

            # No USB cable (or USB switch failed): auto-discover via saved IP, mDNS, hotspot gateway, or subnet scan
            ok, target, mode, msg = connect_dual_wireless(saved_router_ip=router_ip, auto_scan=True)
            self.after(0, self._on_dual_wireless_done, ok, target, mode, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _connect_router_only_clicked(self) -> None:
        router_ip = self.var_saved_router_ip.get().strip()
        if not router_ip:
            self._prompt_router_ip()
            router_ip = self.var_saved_router_ip.get().strip()
            if not router_ip:
                return
        self._set_connect_busy(True, "Connecting Router...")
        self._log(f"Connecting to saved 5 GHz Router IP: {router_ip}...")

        def _worker() -> None:
            ok, target, mode, msg = connect_single_wireless(router_ip, mode="router")
            self.after(0, self._on_dual_wireless_done, ok, target, mode, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _connect_hotspot_only_clicked(self) -> None:
        self._set_connect_busy(True, "Detecting Hotspot...")
        self._log("Detecting phone 5 GHz hotspot Default Gateway via ipconfig...")

        def _worker() -> None:
            gw = detect_hotspot_gateway_ip()
            if not gw:
                self.after(
                    0,
                    self._on_dual_wireless_done,
                    False,
                    None,
                    "",
                    "No Default Gateway IPv4 found via ipconfig.",
                )
                return
            ok, target, mode, msg = connect_single_wireless(gw, mode="hotspot")
            self.after(0, self._on_dual_wireless_done, ok, target, mode, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _disconnect_wireless_clicked(self) -> None:
        self._set_connect_busy(True, "Disconnecting...")

        def _worker() -> None:
            ok, msg = disconnect_wireless_adb()
            self.after(0, self._on_disconnect_wireless_done, ok, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_disconnect_wireless_done(self, _ok: bool, msg: str) -> None:
        self._set_connect_busy(False)
        self._log(msg)
        self.connection_mode = "usb"
        self.refresh_devices()

    def _on_dual_wireless_done(
        self, ok: bool, target: Optional[str], mode: str, msg: str
    ) -> None:
        self._set_connect_busy(False)
        self._log(msg)
        if ok and target:
            self.connection_mode = mode or "router"
            # Auto-remember discovered IP when on home router Wi-Fi (so next connect is instant)
            if self.connection_mode == "router" and ":" in target:
                ip_only = target.split(":", 1)[0].strip()
                if ip_only and ip_only != self.var_saved_router_ip.get().strip():
                    self.var_saved_router_ip.set(ip_only)
                    self._save_router_ip()
            self.refresh_devices(prefer_serial=target)
            self._set_connection_badge(self.connection_mode)
            if self.var_show_temp_hud.get():
                self._fetch_phone_temp_once()
        else:
            self._set_connection_badge("dropped")
            self.var_status.set("Wireless connect failed (see Live Log)")

    # ---- Recorder Actions ----

    def _selected_serial(self) -> str:
        dev_str = self.var_device.get()
        for d in self.devices:
            if d.display_name == dev_str:
                return d.serial
        return ""

    def _scan_mics(self) -> None:
        mics, err = list_windows_mics()
        if err:
            self._log(err)
            if not mics:
                messagebox.showinfo("Microphone Scan", err)
                return
        self.cmb_mic["values"] = mics
        if mics and not self.var_mic_device.get():
            self.var_mic_device.set(mics[0])
        self._log(f"Found {len(mics)} laptop mic(s): {', '.join(mics)}")

    def _save_highlight_clicked(self) -> None:
        if not self.session or not self.session.is_running:
            return
        sec = int(self.var_highlight_sec.get() or 30)
        src = self.session.current_segment_path
        out_dir = Path(self.var_out_dir.get())
        self._log(f"Saving last {sec}s highlight clip...")
        if self.var_hotkeys_beep.get():
            play_beep("clip")

        def _worker() -> None:
            hl_path, msg = save_highlight_clip(src, sec, out_dir)
            if hl_path and self.session:
                self.session.saved_highlights.append(hl_path)
                self.last_recorded_file = hl_path
            self.after(0, self._log, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _open_startup_guide(self) -> None:
        StartupGuideDialog(self)

    def _maybe_open_startup_guide(self) -> None:
        """Open Setup Guide only when scrcpy is missing or no authorized phone is connected."""
        if not find_binary("scrcpy"):
            self._open_startup_guide()
            return
        ready = [d for d in self.devices if d.state == "device"]
        if not ready:
            self._open_startup_guide()

    def _create_shortcut_clicked(self) -> None:
        ok, msg = create_desktop_shortcut(BASE_DIR, "JobertRec")
        self._log(msg)
        if ok:
            messagebox.showinfo("Desktop Shortcut Created", msg)
        else:
            messagebox.showerror("Shortcut Error", msg)

    def _switch_to_wifi_clicked(self) -> None:
        usb_serial = self._find_usb_serial()
        self._set_connect_busy(True, "Switching Wi-Fi...")
        self._log("Switching phone to Wireless ADB (tcpip:5555)...")

        def _worker() -> None:
            ok, target, msg = switch_device_to_wifi(usb_serial)
            self.after(0, self._on_wifi_switch_done, ok, target, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_wifi_switch_done(self, ok: bool, target: Optional[str], msg: str) -> None:
        self._set_connect_busy(False)
        self._log(msg)
        if ok and target:
            self.connection_mode = "router"
            # Auto-save detected phone IP so Router connect works next time without typing
            ip_only = target.split(":", 1)[0].strip()
            if ip_only:
                self.var_saved_router_ip.set(ip_only)
                self._save_router_ip()
        self.refresh_devices(prefer_serial=target or "")
        if ok:
            self._set_connection_badge("router")
            messagebox.showinfo("Wireless Mode Active", msg)
        else:
            messagebox.showwarning("Wi-Fi Switch Failed", msg)

    def _launch_gdrive_setup(self) -> None:
        setup_bat = BASE_DIR / "Setup_GDrive.bat"
        if not setup_bat.is_file():
            messagebox.showerror("Missing Script", f"Setup_GDrive.bat not found in {BASE_DIR}")
            return
        self._log("Launching Setup_GDrive.bat (browser will open to authorize Google Drive)...")
        if os.name == "nt":
            subprocess.Popen(["cmd", "/c", "start", "", str(setup_bat)], cwd=str(BASE_DIR))
        else:
            self._log(f"Run {setup_bat} on Windows to link Google Drive.")

    def _update_queue_button_label(self) -> None:
        folder = Path(self.var_out_dir.get().strip() or str(BASE_DIR / "recordings"))
        queued = load_gdrive_queue(folder / GDRIVE_QUEUE_FILENAME)
        if queued:
            self.btn_upload_all.configure(text=f"Flush Queue ({len(queued)})", bg="#b45309", fg="#ffffff")
        else:
            self.btn_upload_all.configure(text="Upload / Flush Queue", bg=BTN_BG, fg=FG)

    def _upload_existing_clips(self) -> None:
        folder = Path(self.var_out_dir.get().strip() or str(BASE_DIR / "recordings"))
        remote = self.var_gdrive_remote.get().strip() or "gdrive:JobertRec"
        queue_path = folder / GDRIVE_QUEUE_FILENAME
        self.btn_upload_all.configure(state="disabled", text="Uploading...")
        self._log(f"Flushing Google Drive queue & pending clips from {folder} to {remote}...")

        def _worker() -> None:
            q_items = load_gdrive_queue(queue_path)
            if q_items:
                up_q, rem_q, q_msg = flush_gdrive_queue(queue_path, default_remote=remote)
                self.after(0, self._on_upload_existing_done, rem_q == 0 and up_q > 0, q_msg)
            else:
                ok, msg = upload_pending_recordings(folder, remote)
                self.after(0, self._on_upload_existing_done, ok, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_upload_existing_done(self, ok: bool, msg: str) -> None:
        self.btn_upload_all.configure(state="normal")
        self._update_queue_button_label()
        self._log(msg)
        if ok:
            self.var_status.set("Uploaded clips to Google Drive")
            messagebox.showinfo("Uploaded to Google Drive", msg)
        else:
            self.var_status.set("GDrive sync deferred (clips kept locally)")
            messagebox.showwarning("Google Drive Upload", msg)

    def _open_gdrive_folder(self) -> None:
        remote = self.var_gdrive_remote.get().strip() or "gdrive:JobertRec"
        self._log(f"Fetching Google Drive link for {remote}...")

        def _worker() -> None:
            ok, url_or_msg = get_gdrive_folder_url(remote, ensure_exists=True)
            self.after(0, self._on_open_gdrive_done, ok, url_or_msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_open_gdrive_done(self, ok: bool, url_or_msg: str) -> None:
        if ok and url_or_msg.startswith("http"):
            self._log(f"Google Drive Folder Link: {url_or_msg}")
            webbrowser.open(url_or_msg)
        else:
            self._log(url_or_msg)
            messagebox.showwarning("Google Drive Not Linked", url_or_msg)

    def _log(self, msg: str) -> None:
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", msg + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def _ed_log(self, msg: str) -> None:
        self.txt_ed_log.configure(state="normal")
        self.txt_ed_log.insert("end", msg + "\n")
        self.txt_ed_log.see("end")
        self.txt_ed_log.configure(state="disabled")

    def _on_optimization_mode_changed(self) -> None:
        mode = OPT_LABEL_TO_KEY.get(self.var_opt_label.get(), "off")
        if mode == "low_lag_gaming":
            self.var_vcodec.set("h264")
            self.var_bitrate.set(16)
            self.var_fps.set("60")
            self.var_iframe.set("0")
            self.var_audio_dup.set(False)
            self.var_headless.set(True)
            self._log("Optimization Mode -> Low-Lag Gaming: priority=0, H.264 16M 60fps, laptop audio offload (40ms).")
        elif mode == "ultra_light_upscale":
            self.var_vcodec.set("h264")
            self.var_max_size.set("1600")
            self.var_bitrate.set(16)
            self.var_fps.set("60")
            self.var_iframe.set("0")
            self.var_audio_dup.set(False)
            self.var_headless.set(True)
            self._log("Optimization Mode -> Ultra-Light 3D: 1600px capture + auto-upscale to 1080p MP4 on PC.")

    def _refresh_preset_dropdown(self) -> None:
        presets = self.presets_data.get("presets", {})
        self._preset_label_to_key = {}
        labels: List[str] = []
        current_key = self.var_preset.get()
        current_label = ""
        for key, p in presets.items():
            lbl = str(p.get("label") or key).strip()
            # Guard against duplicate display labels
            if lbl in self._preset_label_to_key:
                lbl = f"{lbl} ({key})"
            self._preset_label_to_key[lbl] = key
            labels.append(lbl)
            if key == current_key:
                current_label = lbl
        self.cmb_preset["values"] = labels
        if current_label:
            self.var_preset_label.set(current_label)
        elif labels:
            self.var_preset_label.set(labels[0])
            self.var_preset.set(self._preset_label_to_key[labels[0]])

    def _on_preset_label_selected(self) -> None:
        key = self._preset_label_to_key.get(self.var_preset_label.get())
        if key:
            self.var_preset.set(key)
            self._load_selected_preset()

    def _update_preset_hint(self, p: Dict) -> None:
        ms = int(p.get("max_size", 0) or 0)
        res_txt = "Native res" if ms == 0 else (f"720p ({ms}px)" if ms == 1280 else f"1080p ({ms}px)" if ms == 1920 else f"{ms}px")
        fps = p.get("max_fps", 60)
        br = p.get("video_bitrate_mbps", 16)
        bmode = int(p.get("bitrate_mode", 0) or 0)
        mode_txt = " · CBR wireless-stable" if bmode == 2 else (" · VBR sharp quality" if bmode == 1 else "")
        cloud_txt = " · sends to Google Drive" if p.get("gdrive_auto_move") else " · saves to PC"
        self.var_preset_hint.set(f"{res_txt} · {fps}fps · {br} Mbps{mode_txt}{cloud_txt}")

    def _load_selected_preset(self) -> None:
        key = self.var_preset.get()
        p = self.presets_data.get("presets", {}).get(key)
        if not p:
            return
        self._refresh_preset_dropdown()
        self._update_preset_hint(p)
        self.var_max_size.set(str(p.get("max_size", 0)))
        self.var_fps.set(str(p.get("max_fps", 60)))
        self.var_bitrate.set(int(p.get("video_bitrate_mbps", 16)))
        self.var_vcodec.set(p.get("video_codec", "h264"))
        if p.get("video_encoder"):
            self.var_video_encoder.set(p.get("video_encoder", ""))
        bmode = int(p.get("bitrate_mode", 0) or 0)
        self.var_bitrate_mode_label.set(BITRATE_MODE_LABELS.get(bmode, BITRATE_MODE_LABELS[0]))
        self.var_iframe.set(str(p.get("i_frame_interval", 0)))
        self.var_orient.set(p.get("capture_orientation", "@270"))
        opt_key = p.get("optimization_mode", "off")
        self.var_opt_label.set(OPT_LABELS.get(opt_key, OPT_LABELS["off"]))
        self.var_low_lag_record_only.set(bool(p.get("low_lag_record_only", False)))
        self.var_upscale_720p.set(bool(p.get("upscale_720p_to_1080p", False)))
        self.var_container.set(p.get("container", "mkv"))
        self.var_remux.set(bool(p.get("auto_remux_mp4", True)))
        self.var_auto_reconnect.set(bool(p.get("auto_reconnect", True)))
        self.var_audio.set(bool(p.get("record_audio", True)))
        self.var_audio_dup.set(bool(p.get("audio_dup", False)))
        self.var_acodec.set(p.get("audio_codec", "auto"))
        self.var_abitrate.set(str(p.get("audio_bitrate_kbps", 192)))
        self.var_record_mic.set(bool(p.get("record_mic", False)))
        self.var_mic_device.set(p.get("mic_device", ""))
        self.var_mic_mode_label.set(MIC_MODE_LABELS.get(p.get("mic_mode", "mix"), MIC_MODE_LABELS["mix"]))
        self.var_replay_only.set(bool(p.get("replay_buffer_only", False)))
        self.var_headless.set(bool(p.get("headless", True)))
        self.var_screen_off.set(bool(p.get("turn_screen_off", False)))
        self.var_stay_awake.set(bool(p.get("stay_awake", True)))
        if p.get("gdrive_auto_move"):
            self.var_gdrive_move.set(True)
        self.var_gdrive_remote.set(p.get("gdrive_remote", "gdrive:JobertRec"))

    def _effective_connection_mode(self) -> str:
        serial = self._selected_serial()
        if serial and ":" in serial:
            return self.connection_mode if self.connection_mode in ("router", "hotspot") else "router"
        return "usb"

    def _build_config(self) -> RecordingConfig:
        opt_key = OPT_LABEL_TO_KEY.get(self.var_opt_label.get(), "off")
        mic_mode = MIC_MODE_LABEL_TO_KEY.get(self.var_mic_mode_label.get(), "mix")
        bmode = BITRATE_MODE_LABEL_TO_KEY.get(self.var_bitrate_mode_label.get(), 0)
        conn_mode = self._effective_connection_mode()
        cfg = RecordingConfig(
            label=self.var_preset.get() or "Custom",
            max_size=int(self.var_max_size.get() or 0),
            max_fps=int(self.var_fps.get() or 60),
            video_bitrate_mbps=int(self.var_bitrate.get() or 16),
            video_codec=self.var_vcodec.get(),
            video_encoder=self.var_video_encoder.get().strip(),
            bitrate_mode=bmode,
            i_frame_interval=int(self.var_iframe.get() or 0),
            capture_orientation=self.var_orient.get(),
            optimization_mode=opt_key,
            low_lag_record_only=bool(self.var_low_lag_record_only.get()),
            upscale_720p_to_1080p=bool(self.var_upscale_720p.get()),
            connection_mode=conn_mode,
            container=self.var_container.get(),
            auto_remux_mp4=bool(self.var_remux.get()),
            auto_reconnect=bool(self.var_auto_reconnect.get()),
            record_audio=bool(self.var_audio.get()),
            audio_dup=bool(self.var_audio_dup.get()),
            audio_codec=self.var_acodec.get(),
            audio_bitrate_kbps=int(self.var_abitrate.get() or 192),
            record_mic=bool(self.var_record_mic.get()),
            mic_device=self.var_mic_device.get().strip(),
            mic_mode=mic_mode,
            replay_buffer_only=bool(self.var_replay_only.get()),
            headless=bool(self.var_headless.get()),
            turn_screen_off=bool(self.var_screen_off.get()),
            stay_awake=bool(self.var_stay_awake.get()),
            gdrive_auto_move=bool(self.var_gdrive_move.get()),
            gdrive_remote=self.var_gdrive_remote.get().strip() or "gdrive:JobertRec",
            device_serial=self._selected_serial(),
        )
        cfg.validate()
        return cfg

    def _update_command_preview(self) -> None:
        try:
            cfg = self._build_config()
            scrcpy_bin = find_binary("scrcpy") or "scrcpy.exe"
            sample_out = Path(self.var_out_dir.get()) / f"YYYY-MM-DD_HH-MM-SS_{cfg.connection_mode}.{cfg.container}"
            cmd = build_scrcpy_command(cfg, sample_out, scrcpy_bin)
            text = " ".join(cmd)
            if cfg.record_mic and cfg.mic_device:
                text += f"  + mic[{cfg.mic_mode}]"
            if cfg.auto_reconnect:
                text += "  [auto-reconnect+stitch]"
            if cfg.replay_buffer_only:
                text += "  [replay-buffer-only]"
            if cfg.upscale_720p_to_1080p:
                text += "  &&  ffmpeg 720p->1080p (lanczos+unsharp)"
            elif cfg.optimization_mode == "ultra_light_upscale":
                text += "  &&  ffmpeg 1080p upscale"
            if cfg.gdrive_auto_move:
                text += f"  &&  rclone move (queue on offline) -> {cfg.gdrive_remote}"
        except Exception as exc:
            text = f"[Invalid setting: {exc}]"
        self.txt_cmd.configure(state="normal")
        self.txt_cmd.delete("1.0", "end")
        self.txt_cmd.insert("1.0", text)
        self.txt_cmd.configure(state="disabled")

    def _update_idle_status_guide(self, err: Optional[str]) -> None:
        if self.session and self.session.is_running:
            return
        if err:
            self.var_status.set("scrcpy/adb missing — click Setup Guide")
            return
        if not self.devices:
            self.var_status.set("Plug in your phone or click Wireless / Connect")
            return
        ready = [d for d in self.devices if d.state == "device"]
        if not ready:
            self.var_status.set("Tap 'Allow' on your phone screen")
            return
        self.var_status.set("Ready — press F9 or click Start Recording")

    def refresh_devices(self, prefer_serial: str = "") -> None:
        devices, err = list_adb_devices()
        self.devices = devices
        self._update_queue_button_label()
        if err:
            self.lbl_device_badge.configure(text="scrcpy/adb missing", fg=DANGER)
            self.cmb_device["values"] = []
            self.var_device.set("")
            self._update_idle_status_guide(err)
            self._log(err)
            return

        if not devices:
            self.lbl_device_badge.configure(text="No Phone Connected", fg=WARN)
            self.cmb_device["values"] = []
            self.var_device.set("")
            self._update_idle_status_guide(None)
            return

        labels = [d.display_name for d in devices]
        self.cmb_device["values"] = labels

        chosen = labels[0]
        if prefer_serial:
            for d in devices:
                if d.serial == prefer_serial:
                    chosen = d.display_name
                    break
        self.var_device.set(chosen)

        ready = [d for d in devices if d.state == "device"]
        if ready:
            if any(d.is_wifi for d in ready):
                if self.connection_mode not in ("router", "hotspot"):
                    self.connection_mode = "router"
                self._set_connection_badge(self.connection_mode)
            else:
                self.connection_mode = "usb"
                self._set_connection_badge("usb")
        else:
            self.lbl_device_badge.configure(text="Tap 'Allow USB Debugging'", fg=WARN)
        self._update_idle_status_guide(None)

    def _save_current_preset(self) -> None:
        name = simpledialog.askstring(
            "Save Preset", "Enter preset name (e.g. Gaming Cool):", initialvalue=self.var_preset_label.get() or self.var_preset.get()
        )
        if not name:
            return
        key = name.strip().replace(" ", "_").lower()
        try:
            cfg = self._build_config()
        except Exception as exc:
            messagebox.showerror("Invalid Settings", str(exc))
            return

        payload = asdict(cfg)
        payload.pop("device_serial", None)
        payload["label"] = name.strip()
        self.presets_data.setdefault("presets", {})[key] = payload
        save_presets(self.presets_data)
        self.var_preset.set(key)
        self._refresh_preset_dropdown()
        self._update_preset_hint(payload)
        self._log(f"Saved preset '{name.strip()}' to presets.json.")

    def _choose_out_dir(self) -> None:
        chosen = filedialog.askdirectory(initialdir=self.var_out_dir.get())
        if chosen:
            self.var_out_dir.set(chosen)

    def _open_out_dir(self) -> None:
        path = Path(self.var_out_dir.get())
        path.mkdir(parents=True, exist_ok=True)
        if os.name == "nt":
            os.startfile(str(path))
        else:
            subprocess.Popen(["xdg-open", str(path)])

    def _toggle_recording(self) -> None:
        if self.session and self.session.is_running:
            self.btn_record.configure(state="disabled", text="Stopping...")
            self.btn_highlight.configure(state="disabled")
            self.var_status.set("Finalizing...")
            if self.var_hotkeys_beep.get():
                play_beep("stop")
            self.session.stop()
            return

        scrcpy_bin = find_binary("scrcpy")
        if not scrcpy_bin:
            messagebox.showerror(
                "scrcpy Not Found",
                f"Download scrcpy-win64 from:\nhttps://github.com/Genymobile/scrcpy/releases\n\n"
                f"Extract it into:\n{BASE_DIR / 'scrcpy'}",
            )
            return

        try:
            cfg = self._build_config()
        except Exception as exc:
            messagebox.showerror("Invalid Settings", str(exc))
            return

        if cfg.record_mic and not cfg.mic_device:
            messagebox.showwarning("Select Mic", "Click 'Scan Mics' and select a laptop microphone first (or uncheck Record Laptop Mic).")
            return

        out_path = make_output_path(
            Path(self.var_out_dir.get()),
            cfg.container,
            mode=cfg.connection_mode,
        )
        self.session = RecordingSession(
            config=cfg,
            output_path=out_path,
            scrcpy_bin=scrcpy_bin,
            on_log=lambda line: self.after(0, self._log, line),
            on_exit=lambda rc, raw_p, mp4_p, moved: self.after(
                0, self._on_recording_finished, rc, raw_p, mp4_p, moved
            ),
            on_status=lambda state: self.after(0, self._set_connection_badge, state),
        )
        self.session.start()
        if self.var_hotkeys_beep.get():
            play_beep("start")
        self.btn_record.configure(text="Stop Recording (F9)", bg=DANGER)
        self.btn_highlight.configure(state="normal")
        self._tick_timer()
        # Only poll phone temperature during active capture
        if self.var_show_temp_hud.get():
            if self._hud_poll_job:
                self.after_cancel(self._hud_poll_job)
            self._hud_poll_job = self.after(5000, self._poll_phone_temp_hud)

    def _tick_timer(self) -> None:
        if self.session and self.session.is_running:
            secs = int(self.session.elapsed_seconds)
            mm, ss = divmod(secs, 60)
            mb = self.session.file_size_mb
            if self.session.reconnecting:
                self.var_status.set(f"RECONNECTING (Part {self.session.part_number} saved) | {mb:.1f} MB")
            elif self.session.part_number > 1:
                self.var_status.set(f"REC (Part {self.session.part_number})  {mm:02d}:{ss:02d}  |  {mb:.1f} MB")
            else:
                self.var_status.set(f"REC  {mm:02d}:{ss:02d}  |  {mb:.1f} MB")
            self.after(500, self._tick_timer)

    def _on_recording_finished(
        self, rc: int, raw_path: Path, mp4_path: Optional[Path], moved_to_cloud: bool
    ) -> None:
        self.btn_record.configure(state="normal", text="Start Recording (F9)", bg=ACCENT)
        self.btn_highlight.configure(state="disabled")
        if self._hud_poll_job:
            self.after_cancel(self._hud_poll_job)
            self._hud_poll_job = None
        self._update_queue_button_label()
        if moved_to_cloud:
            self.var_status.set("Uploaded to Google Drive (0 MB on PC)")
            return
        if self.session and self.session.queued_for_gdrive:
            final_file = mp4_path or raw_path
            if final_file.is_file() and final_file.stat().st_size > 0:
                self.last_recorded_file = final_file
            self.var_status.set(f"Saved & queued for Drive: {final_file.name}")
            return
        if self.session and self.session.config.replay_buffer_only:
            cnt = len(self.session.saved_highlights)
            self.var_status.set(f"Replay Buffer stopped — kept {cnt} highlight(s)")
            return
        final_file = mp4_path or raw_path
        if final_file.is_file() and final_file.stat().st_size > 0:
            self.last_recorded_file = final_file
            mb = final_file.stat().st_size / (1024 * 1024)
            tag = "Dropped — Saved" if (self.session and self.session.connection_state == "dropped") else "Saved"
            audio_tag = ""
            if self.session and self.session.config.record_audio:
                if self.session.last_has_audio is True:
                    audio_tag = " · Audio OK"
                elif self.session.last_has_audio is False:
                    audio_tag = " · NO AUDIO!"
            self.var_status.set(f"{tag}: {final_file.name} ({mb:.1f} MB){audio_tag}")
        else:
            self.var_status.set(f"Stopped (code {rc}) — check log")

    # ---- LosslessCut-Style Editor Logic ----

    def _ed_browse_input(self) -> None:
        chosen = filedialog.askopenfilename(
            initialdir=self.var_out_dir.get(),
            filetypes=[("Video Files", "*.mp4 *.mkv *.mov *.avi *.webm"), ("All Files", "*.*")],
        )
        if chosen:
            self._ed_load_video(Path(chosen))

    def _ed_load_last_recording(self) -> None:
        if self.last_recorded_file and self.last_recorded_file.is_file():
            self._ed_load_video(self.last_recorded_file)
            return
        out_dir = Path(self.var_out_dir.get())
        candidates = sorted(
            [p for p in out_dir.rglob("*") if p.is_file() and p.suffix.lower() in (".mp4", ".mkv")],
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        if candidates:
            self._ed_load_video(candidates[0])
        else:
            messagebox.showinfo("No Recording Found", f"No .mp4 or .mkv recordings found in {out_dir}")

    def _ed_load_video(self, path: Path) -> None:
        self.var_ed_input.set(str(path))
        self.var_ed_output.set(str(path.with_name(f"{path.stem}_cut.mp4")))
        dur, streams = probe_media_details(path)
        self.ed_duration = dur or 0.0
        self.ed_playhead = min(1.0, self.ed_duration * 0.1) if self.ed_duration > 0 else 0.0
        self.ed_segments = [[0.0, self.ed_duration]] if self.ed_duration > 0 else []
        self.ed_active_seg_idx = 0
        self.ed_streams = streams
        self._ed_wave_photo = None

        self._ed_rebuild_tracks_ui()
        self._ed_refresh_segments_ui()
        self._ed_refresh_clip_listbox()
        self._ed_draw_timeline()
        self._ed_update_timecode()
        self._ed_update_mode_badge()
        self.var_ed_status.set(f"Loaded {path.name} ({format_timestamp(self.ed_duration)})")
        self._ed_schedule_preview(delay_ms=10)
        self._ed_render_waveform_async(path)

    def _ed_render_waveform_async(self, path: Path) -> None:
        w = max(480, self.ed_timeline.winfo_width() or 560)

        def _worker() -> None:
            png, _ = extract_waveform_png(path, width=w, height=54, out_png=self._ed_wave_png)
            self.after(0, self._ed_apply_waveform, png)

        threading.Thread(target=_worker, daemon=True).start()

    def _ed_apply_waveform(self, png_path: Optional[Path]) -> None:
        if png_path and png_path.is_file():
            try:
                self._ed_wave_photo = tk.PhotoImage(file=str(png_path))
                self._ed_draw_timeline()
            except Exception:
                pass

    def _ed_rebuild_tracks_ui(self) -> None:
        for child in self.tracks_frame.winfo_children():
            child.destroy()
        self.ed_stream_vars.clear()
        if not self.ed_streams:
            ttk.Label(self.tracks_frame, text="No stream details found.", style="Muted.TLabel").pack(anchor="w")
            return
        for st in self.ed_streams:
            var = tk.BooleanVar(value=True)
            self.ed_stream_vars.append((st.map_spec, var))
            ttk.Checkbutton(
                self.tracks_frame,
                text=f"[{st.map_spec}] {st.stream_type} ({st.codec}) — {st.summary[:34]}",
                variable=var,
            ).pack(anchor="w", pady=1)

    def _ed_refresh_segments_ui(self) -> None:
        self.lst_segments.delete(0, "end")
        for idx, (s, e) in enumerate(self.ed_segments, start=1):
            dur = max(0.0, e - s)
            marker = "*" if (idx - 1) == self.ed_active_seg_idx else " "
            self.lst_segments.insert(
                "end", f"{marker}Seg {idx}: {format_timestamp(s)} -> {format_timestamp(e)} ({dur:.1f}s)"
            )
        if self.ed_segments and 0 <= self.ed_active_seg_idx < len(self.ed_segments):
            self.lst_segments.selection_clear(0, "end")
            self.lst_segments.selection_set(self.ed_active_seg_idx)

    def _ed_on_segment_selected(self, _event: tk.Event) -> None:
        sel = self.lst_segments.curselection()
        if not sel:
            return
        self.ed_active_seg_idx = sel[0]
        if 0 <= self.ed_active_seg_idx < len(self.ed_segments):
            self.ed_playhead = self.ed_segments[self.ed_active_seg_idx][0]
            self._ed_draw_timeline()
            self._ed_update_timecode()
            self._ed_schedule_preview(delay_ms=20)

    def _ed_set_seg_start(self) -> None:
        if self.ed_duration <= 0:
            return
        if not self.ed_segments:
            self.ed_segments.append([self.ed_playhead, self.ed_duration])
            self.ed_active_seg_idx = 0
        else:
            seg = self.ed_segments[self.ed_active_seg_idx]
            seg[0] = self.ed_playhead
            if seg[1] <= seg[0] + 0.1:
                seg[1] = self.ed_duration
        self._ed_refresh_segments_ui()
        self._ed_draw_timeline()
        self._ed_update_timecode()

    def _ed_set_seg_end(self) -> None:
        if self.ed_duration <= 0:
            return
        if not self.ed_segments:
            self.ed_segments.append([0.0, self.ed_playhead])
            self.ed_active_seg_idx = 0
        else:
            seg = self.ed_segments[self.ed_active_seg_idx]
            seg[1] = self.ed_playhead
            if seg[0] >= seg[1] - 0.1:
                seg[0] = 0.0
        self._ed_refresh_segments_ui()
        self._ed_draw_timeline()
        self._ed_update_timecode()

    def _ed_split_segment(self) -> None:
        if self.ed_duration <= 0 or not self.ed_segments:
            return
        seg = self.ed_segments[self.ed_active_seg_idx]
        if seg[0] + 0.2 < self.ed_playhead < seg[1] - 0.2:
            old_end = seg[1]
            seg[1] = self.ed_playhead
            self.ed_segments.insert(self.ed_active_seg_idx + 1, [self.ed_playhead, old_end])
            self.ed_active_seg_idx += 1
            self._ed_refresh_segments_ui()
            self._ed_draw_timeline()
            self._ed_update_timecode()
            self._ed_log(f"Split segment at {format_timestamp(self.ed_playhead)}")

    def _ed_add_segment(self) -> None:
        if self.ed_duration <= 0:
            return
        start = self.ed_playhead
        end = min(self.ed_duration, start + max(5.0, self.ed_duration * 0.15))
        if end <= start + 0.2:
            start = max(0.0, self.ed_duration - 5.0)
            end = self.ed_duration
        self.ed_segments.append([start, end])
        self.ed_active_seg_idx = len(self.ed_segments) - 1
        self._ed_refresh_segments_ui()
        self._ed_draw_timeline()
        self._ed_update_timecode()

    def _ed_delete_segment(self) -> None:
        if len(self.ed_segments) <= 1:
            if self.ed_duration > 0:
                self.ed_segments = [[0.0, self.ed_duration]]
                self.ed_active_seg_idx = 0
        else:
            self.ed_segments.pop(self.ed_active_seg_idx)
            self.ed_active_seg_idx = max(0, min(self.ed_active_seg_idx, len(self.ed_segments) - 1))
        self._ed_refresh_segments_ui()
        self._ed_draw_timeline()
        self._ed_update_timecode()

    def _ed_auto_trim_2s(self) -> None:
        if self.ed_duration <= 5.0:
            messagebox.showinfo("Video Too Short", "Load a video longer than 5 seconds for Auto-Trim 2s.")
            return
        self.ed_segments = [[2.0, self.ed_duration - 2.0]]
        self.ed_active_seg_idx = 0
        self.ed_playhead = 2.0
        self._ed_refresh_segments_ui()
        self._ed_draw_timeline()
        self._ed_update_timecode()
        self._ed_schedule_preview(delay_ms=20)

    def _ed_browse_output(self) -> None:
        chosen = filedialog.asksaveasfilename(
            initialdir=self.var_out_dir.get(),
            defaultextension=".mp4",
            filetypes=[("MP4 Video", "*.mp4")],
        )
        if chosen:
            self.var_ed_output.set(chosen)

    def _ed_is_lossless(self) -> bool:
        return not self.ed_extra_clips

    def _ed_update_mode_badge(self) -> None:
        if self._ed_is_lossless():
            self.var_ed_mode_badge.set("Mode: LosslessCut Instant Copy (0% quality loss)")
            self.lbl_mode_badge.configure(fg=SUCCESS)
        else:
            self.var_ed_mode_badge.set("Mode: Multi-Clip Concat")
            self.lbl_mode_badge.configure(fg="#93c5fd")

    def _ed_timeline_drag(self, event: tk.Event) -> None:
        if self.ed_duration <= 0:
            return
        w = max(1, self.ed_timeline.winfo_width())
        frac = max(0.0, min(1.0, event.x / float(w)))
        self.ed_playhead = frac * self.ed_duration
        self._ed_draw_timeline()
        self._ed_update_timecode()
        self._ed_schedule_preview(delay_ms=100)

    def _ed_nudge(self, delta: float) -> None:
        if self.ed_duration <= 0:
            return
        self.ed_playhead = max(0.0, min(self.ed_duration, self.ed_playhead + delta))
        self._ed_draw_timeline()
        self._ed_update_timecode()
        self._ed_schedule_preview(delay_ms=25)

    def _ed_draw_timeline(self) -> None:
        c = self.ed_timeline
        c.delete("all")
        w = max(10, c.winfo_width())
        h = max(10, c.winfo_height())
        c.create_rectangle(0, 0, w, h, fill="#101218", outline="")

        if self._ed_wave_photo is not None:
            c.create_image(w // 2, h // 2, image=self._ed_wave_photo, anchor="center")

        if self.ed_duration <= 0:
            return

        # Draw each kept segment block (LosslessCut multi-segment style)
        for idx, (s, e) in enumerate(self.ed_segments):
            x1 = int((s / self.ed_duration) * w)
            x2 = int((e / self.ed_duration) * w)
            col = SEG_COLORS[idx % len(SEG_COLORS)]
            is_active = idx == self.ed_active_seg_idx
            c.create_rectangle(
                x1,
                4,
                max(x1 + 3, x2),
                h - 4,
                fill=col,
                stipple="gray50",
                outline="#ffffff" if is_active else col,
                width=2 if is_active else 1,
            )
            if x2 - x1 > 22:
                c.create_text(
                    x1 + 12, 14, text=f"#{idx + 1}", fill="#ffffff", font=("Segoe UI", 8, "bold")
                )

        # Playhead line
        px = int((self.ed_playhead / self.ed_duration) * w)
        c.create_line(px, 0, px, h, fill="#ffffff", width=2)

    def _ed_update_timecode(self) -> None:
        if self.ed_duration <= 0:
            self.var_ed_timecode.set("Playhead: 00:00:00.00  |  Segments: 0")
            return
        total_keep = sum(max(0.0, e - s) for s, e in self.ed_segments)
        self.var_ed_timecode.set(
            f"Playhead: {format_timestamp(self.ed_playhead)} / {format_timestamp(self.ed_duration)}  |  "
            f"Kept: {len(self.ed_segments)} seg ({total_keep:.1f}s)  |  Keys: I=Start  O=End  S=Split"
        )

    def _ed_schedule_preview(self, delay_ms: int = 120) -> None:
        if self._ed_preview_job:
            self.after_cancel(self._ed_preview_job)
        self._ed_preview_job = self.after(delay_ms, self._ed_render_preview_async)

    def _ed_render_preview_async(self) -> None:
        self._ed_preview_job = None
        inp = Path(self.var_ed_input.get().strip())
        if not inp.is_file():
            return
        self._ed_preview_seq += 1
        seq = self._ed_preview_seq
        ts = self.ed_playhead

        def _worker() -> None:
            png_path, err = extract_preview_frame_png(
                video_path=inp,
                timestamp_sec=ts,
                max_width=560,
                max_height=315,
                out_png=self._ed_preview_png,
            )
            self.after(0, self._ed_apply_preview_frame, seq, png_path, err)

        threading.Thread(target=_worker, daemon=True).start()

    def _ed_apply_preview_frame(self, seq: int, png_path: Optional[Path], err: Optional[str]) -> None:
        if seq != self._ed_preview_seq:
            return
        if not png_path or not png_path.is_file():
            if err:
                self.var_ed_status.set(f"Preview error: {err[:65]}")
            return
        try:
            photo = tk.PhotoImage(file=str(png_path))
            self._ed_preview_photo = photo
            self.ed_canvas.delete("all")
            self.ed_canvas.create_image(280, 157, image=photo, anchor="center")
        except Exception as exc:
            self.var_ed_status.set(f"Preview error: {exc}")

    def _ed_capture_snapshot(self) -> None:
        inp = Path(self.var_ed_input.get().strip())
        if not inp.is_file():
            messagebox.showinfo("Load Video First", "Open a video first to capture a snapshot.")
            return
        snap_dir = inp.parent / "snapshots"
        snap_dir.mkdir(parents=True, exist_ok=True)
        out_png = snap_dir / f"{inp.stem}_frame_{self.ed_playhead:.2f}s.png"
        png, err = extract_preview_frame_png(
            video_path=inp,
            timestamp_sec=self.ed_playhead,
            max_width=0,
            max_height=0,
            out_png=out_png,
        )
        if png:
            msg = f"Saved full-res snapshot: snapshots/{png.name}"
            self._ed_log(msg)
            self.var_ed_status.set(msg)
            if self.var_hotkeys_beep.get():
                play_beep("clip")
        else:
            messagebox.showerror("Snapshot Failed", err or "Could not capture frame.")

    def _ed_play_ffplay(self) -> None:
        inp = Path(self.var_ed_input.get().strip())
        if not inp.is_file():
            messagebox.showinfo("Load Video First", "Open a video first to preview playback.")
            return
        ffplay_bin = find_binary("ffplay")
        if not ffplay_bin:
            messagebox.showinfo("ffplay Not Found", "ffplay.exe was not found on PATH.")
            return
        s_str, e_str = "", ""
        if self.ed_segments and 0 <= self.ed_active_seg_idx < len(self.ed_segments):
            seg = self.ed_segments[self.ed_active_seg_idx]
            s_str = format_timestamp(seg[0])
            e_str = format_timestamp(seg[1])
        cmd = build_ffplay_preview_command(
            input_path=inp,
            trim_start=s_str,
            trim_end=e_str,
            ffplay_bin=ffplay_bin,
        )
        self._ed_log(f"Live Preview: {' '.join(cmd)}")
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        subprocess.Popen(cmd, creationflags=creationflags)

    def _ed_refresh_clip_listbox(self) -> None:
        self.lst_clips.delete(0, "end")
        main_str = self.var_ed_input.get().strip()
        if main_str:
            self.lst_clips.insert("end", f"[1] {Path(main_str).name}  (Active Cuts)")
        for idx, clip in enumerate(self.ed_extra_clips, start=2):
            self.lst_clips.insert("end", f"[{idx}] {clip.name}")

    def _ed_add_clip(self) -> None:
        chosen = filedialog.askopenfilename(
            initialdir=self.var_out_dir.get(),
            filetypes=[("Video Files", "*.mp4 *.mkv *.mov *.avi *.webm"), ("All Files", "*.*")],
        )
        if chosen:
            self.ed_extra_clips.append(Path(chosen))
            self._ed_refresh_clip_listbox()
            self._ed_update_mode_badge()

    def _ed_move_clip(self, direction: int) -> None:
        sel = self.lst_clips.curselection()
        if not sel or sel[0] == 0:
            return
        extra_idx = sel[0] - 1
        new_idx = extra_idx + direction
        if 0 <= new_idx < len(self.ed_extra_clips):
            self.ed_extra_clips[extra_idx], self.ed_extra_clips[new_idx] = (
                self.ed_extra_clips[new_idx],
                self.ed_extra_clips[extra_idx],
            )
            self._ed_refresh_clip_listbox()
            self.lst_clips.selection_set(new_idx + 1)

    def _ed_remove_clip(self) -> None:
        sel = self.lst_clips.curselection()
        if not sel or sel[0] == 0:
            return
        extra_idx = sel[0] - 1
        if 0 <= extra_idx < len(self.ed_extra_clips):
            self.ed_extra_clips.pop(extra_idx)
            self._ed_refresh_clip_listbox()
            self._ed_update_mode_badge()

    def _ed_reset_filters(self) -> None:
        if self.ed_duration > 0:
            self.ed_segments = [[0.0, self.ed_duration]]
            self.ed_active_seg_idx = 0
        self.ed_extra_clips.clear()
        self._ed_refresh_segments_ui()
        self._ed_refresh_clip_listbox()
        self._ed_draw_timeline()
        self._ed_update_timecode()
        self._ed_update_mode_badge()
        self._ed_schedule_preview(delay_ms=20)

    def _ed_run_export(self) -> None:
        inp = Path(self.var_ed_input.get().strip())
        out_str = self.var_ed_output.get().strip()
        if not inp.is_file():
            messagebox.showerror("Missing Input", "Open a video first.")
            return
        out = Path(out_str) if out_str else inp.with_name(f"{inp.stem}_cut.mp4")
        self.var_ed_output.set(str(out))

        segs = [(s, e) for s, e in self.ed_segments]
        selected_maps = [mp for mp, v in self.ed_stream_vars if v.get()] if self.ed_stream_vars else None
        extra = list(self.ed_extra_clips)

        self.btn_ed_export.configure(state="disabled", text="Exporting...")
        self.var_ed_status.set("Exporting with FFmpeg...")

        def _worker() -> None:
            files, msg = export_cut_segments(
                input_path=inp,
                output_path=out,
                segments=segs,
                merge_segments=bool(self.var_ed_merge_segs.get()),
                selected_maps=selected_maps,
                extra_clips=extra if extra else None,
                on_log=lambda line: self.after(0, self._ed_log, line),
            )
            self.after(0, self._on_ed_export_done, files, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_ed_export_done(self, files: List[Path], msg: str) -> None:
        self.btn_ed_export.configure(state="normal", text="Export Lossless (-c copy)")
        self._ed_log(msg)
        self.var_ed_status.set(msg)
        if files:
            self.last_edited_file = files[0]
            if self.var_hotkeys_beep.get():
                play_beep("clip")
            messagebox.showinfo("Export Complete", msg)
        else:
            messagebox.showerror("Export Failed", msg)

    def _ed_upload_gdrive(self) -> None:
        target = self.last_edited_file or Path(self.var_ed_output.get().strip())
        if not target.is_file():
            messagebox.showinfo("No Export Found", "Export a video first before uploading.")
            return
        remote = self.var_gdrive_remote.get().strip() or "gdrive:JobertRec"
        self.btn_ed_gdrive.configure(state="disabled", text="Uploading...")
        self._ed_log(f"Uploading {target.name} to {remote}...")

        def _worker() -> None:
            ok, msg = move_to_gdrive(target, remote)
            self.after(0, self._on_ed_gdrive_done, ok, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_ed_gdrive_done(self, ok: bool, msg: str) -> None:
        self.btn_ed_gdrive.configure(state="normal", text="Upload GDrive")
        self._ed_log(msg)
        self.var_ed_status.set(msg)
        if ok:
            messagebox.showinfo("Uploaded to Google Drive", msg)
        else:
            messagebox.showwarning("Upload Failed", msg)

    def _on_close(self) -> None:
        self.hotkey_listener.stop()
        if self._hud_poll_job:
            self.after_cancel(self._hud_poll_job)
        if self.session and self.session.is_running:
            self.session.stop()
        self.destroy()


if __name__ == "__main__":
    app = JobertRecApp()
    app.mainloop()
