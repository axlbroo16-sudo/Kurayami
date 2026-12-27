"""KurayamiRec v3.3 — Monochrome Studio Console (Tkinter, zero pip installs).

Single-window studio shell with live Dark / Light monochrome themes and three views:
- Recorder: USB & wireless ADB discovery, quality presets, encoding grid, collapsible
  advanced drawer (router IP, HW encoder, bitrate mode, command preview), global hotkeys
  (F9 start/stop, F10 highlight), optional laptop-only temp & battery HUD, laptop mic
  options (mix or separate 2 tracks), and Google Drive zero-storage queue.
- Lossless Trimmer: Waveform-backed multi-segment timeline, I / O / S keyboard cuts,
  instant lossless copy export, track/stream toggles, snapshots, ffplay preview, and
  multi-clip concatenation.
- Setup Guide: Integrated pre-flight system checks (scrcpy/adb, phone, FFmpeg, rclone),
  Google Drive setup, Desktop shortcut creator, and quick instructions.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import tempfile
import threading
import tkinter as tk
import tkinter.font as tkfont
import webbrowser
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
    check_gdrive_status,
    connect_dual_wireless,
    connect_single_wireless,
    create_desktop_shortcut,
    detect_hotspot_gateway_ip,
    disconnect_wireless_adb,
    export_cut_segments,
    extract_preview_frame_png,
    extract_waveform_png,
    find_asset,
    find_binary,
    flush_gdrive_queue,
    format_timestamp,
    get_gdrive_folder_url,
    get_phone_battery_info,
    list_adb_devices,
    list_scrcpy_encoders,
    list_windows_mics,
    load_gdrive_queue,
    load_presets,
    make_output_path,
    move_to_gdrive,
    pick_best_hw_encoder,
    play_beep,
    probe_media_details,
    save_highlight_clip,
    save_presets,
    switch_device_to_wifi,
    upload_pending_recordings,
)

THEMES: Dict[str, Dict[str, str]] = {
    "dark": {
        "chrome": "#050506",
        "app": "#0a0a0b",
        "card": "#111113",
        "raised": "#18181b",
        "hover": "#222226",
        "recessed": "#09090b",
        "border": "#1e1e22",
        "border_strong": "#2e2e34",
        "text_primary": "#f4f4f5",
        "text_secondary": "#a1a1aa",
        "text_muted": "#85858f",
        "btn_primary_bg": "#ffffff",
        "btn_primary_hover": "#e4e4e7",
        "btn_primary_fg": "#09090b",
        "accent": "#ffffff",
        "accent_fg": "#09090b",
        "positive": "#98b4a0",
        "warning": "#cbb282",
        "danger": "#cf8a8d",
        "stop_rec_bg": "#cf8a8d",
        "stop_rec_hover": "#c27a7e",
        "stop_rec_fg": "#09090b",
        "disabled_bg": "#141417",
        "disabled_fg": "#52525b",
        "trough": "#1e1e22",
        "waveform": "#71717a",
        "seg_active_fill": "#27272a",
        "seg_active_border": "#ffffff",
        "seg_inactive_fill": "#18181b",
        "seg_inactive_border": "#3f3f46",
        "seg_tag_bg": "#ffffff",
        "seg_tag_fg": "#09090b",
        "seg_inactive_tag_bg": "#222226",
        "seg_inactive_tag_fg": "#a1a1aa",
        "playhead": "#ffffff",
        "listbox_sel_bg": "#27272a",
        "listbox_sel_fg": "#f4f4f5",
    },
    "light": {
        "chrome": "#f4f4f5",
        "app": "#fafafa",
        "card": "#ffffff",
        "raised": "#f4f4f5",
        "hover": "#e4e4e7",
        "recessed": "#ffffff",
        "border": "#e4e4e7",
        "border_strong": "#d4d4d8",
        "text_primary": "#09090b",
        "text_secondary": "#52525b",
        "text_muted": "#666670",
        "btn_primary_bg": "#09090b",
        "btn_primary_hover": "#27272a",
        "btn_primary_fg": "#ffffff",
        "accent": "#09090b",
        "accent_fg": "#ffffff",
        "positive": "#2d5a3f",
        "warning": "#7a5a1e",
        "danger": "#8f2d32",
        "stop_rec_bg": "#8f2d32",
        "stop_rec_hover": "#752428",
        "stop_rec_fg": "#ffffff",
        "disabled_bg": "#f4f4f5",
        "disabled_fg": "#a1a1aa",
        "trough": "#e4e4e7",
        "waveform": "#71717a",
        "seg_active_fill": "#e4e4e7",
        "seg_active_border": "#09090b",
        "seg_inactive_fill": "#f4f4f5",
        "seg_inactive_border": "#a1a1aa",
        "seg_tag_bg": "#09090b",
        "seg_tag_fg": "#ffffff",
        "seg_inactive_tag_bg": "#e4e4e7",
        "seg_inactive_tag_fg": "#52525b",
        "playhead": "#09090b",
        "listbox_sel_bg": "#e4e4e7",
        "listbox_sel_fg": "#09090b",
    },
}

OPT_LABELS = {
    "off": "Off (manual settings)",
    "low_lag_gaming": "Low-lag gaming (zero touch delay)",
    "ultra_light_upscale": "Ultra-light 3D (1600px to 1080p upscale)",
}
OPT_LABEL_TO_KEY = {v: k for k, v in OPT_LABELS.items()}

MIC_MODE_LABELS = {
    "mix": "Mix game and mic (1 track)",
    "separate_tracks": "Separate 2 tracks (for editing)",
}
MIC_MODE_LABEL_TO_KEY = {v: k for k, v in MIC_MODE_LABELS.items()}

BITRATE_MODE_LABELS = {
    0: "Default",
    1: "1 — VBR (USB / strong 5 GHz)",
    2: "2 — CBR (wireless stability)",
}
BITRATE_MODE_LABEL_TO_KEY = {v: k for k, v in BITRATE_MODE_LABELS.items()}

CONN_BADGE_MAP: Dict[str, Tuple[str, str]] = {
    "usb": ("USB", "positive"),
    "router": ("Wi-Fi Router", "positive"),
    "hotspot": ("5 GHz Hotspot", "text_primary"),
    "reconnecting": ("Reconnecting", "warning"),
    "dropped": ("Dropped", "danger"),
    "none": ("No phone", "warning"),
    "auth": ("Allow USB", "warning"),
    "missing": ("scrcpy missing", "danger"),
}

GUIDE_TAG_TONES: Dict[str, str] = {
    "ready": "positive",
    "missing": "danger",
    "action": "warning",
    "waiting": "warning",
    "running": "warning",
    "optional": "text_muted",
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


class KurayamiRecApp(tk.Tk):
    def __init__(self) -> None:
        if os.name == "nt":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    "KurayamiRec.StudioConsole.3"
                )
            except Exception:
                pass
        super().__init__()
        self.title("KurayamiRec v3.3 — Studio Console")
        self._app_icon_photo: Optional[tk.PhotoImage] = None
        self._brand_icon_photo: Optional[tk.PhotoImage] = None
        self._load_app_icons()
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        init_w = min(1060, max(980, screen_w - 40))
        init_h = min(860, max(640, screen_h - 64))
        self.geometry(f"{init_w}x{init_h}")
        self.minsize(980, 640)

        self.presets_data: Dict = load_presets()
        saved_theme = str(self.presets_data.get("ui_theme", "dark")).strip().lower()
        self.theme_name: str = saved_theme if saved_theme in THEMES else "dark"

        self.devices: List[AdbDevice] = []
        self.encoders: List[EncoderInfo] = []
        self.connection_mode: str = "usb"
        self.session: Optional[RecordingSession] = None
        self.last_recorded_file: Optional[Path] = None
        self.last_edited_file: Optional[Path] = None
        self._hud_poll_job: Optional[str] = None
        self._advanced_open: bool = False
        self.active_view: str = "recorder"
        self.active_ed_subtab: str = "cuts"

        # UI theme & state trackers
        self._conn_badge_key: str = "checking"
        self._conn_badge_text: str = "Checking USB"
        self._thermal_level: str = "unknown"
        self._enc_hint_tone: str = "text_muted"
        self._guide_shortcut_tone: str = "text_secondary"
        self._queued_count: int = 0
        self._ed_mode_is_concat: bool = False
        self._is_recording_ui: bool = False
        self._status_active_tone: str = "text_secondary"

        # Theme registries
        self._themed_frames: List[Tuple[tk.Widget, str]] = []
        self._themed_cards: List[Tuple[tk.Frame, str]] = []
        self._themed_hairlines: List[Tuple[tk.Frame, str]] = []
        self._themed_labels: List[Tuple[tk.Label, str, str]] = []
        self._themed_beds: List[Tuple[tk.Widget, str, str, str]] = []
        self._themed_scales: List[tk.Scale] = []
        self._themed_buttons: List[Dict] = []
        self._btn_registry_map: Dict[tk.Widget, Dict] = {}
        self._comboboxes: List[ttk.Combobox] = []
        self._nav_tabs: Dict[str, Dict] = {}
        self._ed_subtabs: Dict[str, Dict] = {}
        self._guide_rows: Dict[str, Dict] = {}
        self._guide_step_bodies: List[tk.Label] = []

        # Lossless Trimmer state
        self.ed_duration: float = 0.0
        self.ed_playhead: float = 0.0
        self.ed_segments: List[List[float]] = []
        self.ed_active_seg_idx: int = 0
        self.ed_streams: List[MediaStream] = []
        self.ed_stream_vars: List[Tuple[str, tk.BooleanVar]] = []
        self.ed_extra_clips: List[Path] = []
        self._ed_preview_photo: Optional[tk.PhotoImage] = None
        self._ed_wave_photo: Optional[tk.PhotoImage] = None
        self._ed_preview_job: Optional[str] = None
        self._ed_preview_seq: int = 0
        self._ed_preview_png = Path(tempfile.gettempdir()) / "kurayamirec_live_preview.png"
        self._ed_wave_png = Path(tempfile.gettempdir()) / "kurayamirec_waveform.png"

        self.hotkey_listener = WindowsHotkeyListener(
            on_f9=lambda: self.after(0, self._hotkey_f9_triggered),
            on_f10=lambda: self.after(0, self._hotkey_f10_triggered),
        )

        self._init_fonts()
        self._style = ttk.Style(self)
        self._style.theme_use("clam")
        self._configure_ttk_styles()
        self.configure(bg=self.T["app"])

        self._init_vars()
        self._build_ui()
        self._bind_editor_keys()
        self._load_selected_preset()
        self.refresh_devices()
        self._update_command_preview()
        self._sync_hotkeys()
        self._sync_temp_hud()
        self._apply_theme()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Route initial view: open Setup Guide when enabled and tools/authorized phone are missing
        if self.presets_data.get("show_startup_guide", True) and (
            not find_binary("scrcpy") or not any(d.state == "device" for d in self.devices)
        ):
            self._switch_view("guide", cached_devices=self.devices)
        else:
            self._switch_view("recorder")

        self.after(20, self._sync_windows_titlebar)

    @property
    def T(self) -> Dict[str, str]:
        return THEMES[self.theme_name]

    # ---- Typography & Theme Engine ----

    def _init_fonts(self) -> None:
        try:
            installed = {f.lower() for f in tkfont.families(self)}
        except Exception:
            installed = set()
        self._font_ui = "Segoe UI"
        self._has_segoe_semi = "segoe ui semibold" in installed
        self._font_semi = "Segoe UI Semibold" if self._has_segoe_semi else "Segoe UI"
        self._font_mono = "Cascadia Mono" if "cascadia mono" in installed else "Consolas"

    def _font(self, size: int = 9, role: str = "regular") -> Tuple:
        if role == "semibold":
            if self._has_segoe_semi:
                return (self._font_semi, size)
            return (self._font_ui, size, "bold")
        if role == "mono":
            return (self._font_mono, size)
        return (self._font_ui, size)

    def _sync_windows_titlebar(self) -> None:
        if os.name != "nt":
            return
        try:
            self.update_idletasks()
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
            dark = ctypes.c_int(1 if self.theme_name == "dark" else 0)
            dwm = ctypes.windll.dwmapi.DwmSetWindowAttribute
            for attr in (20, 19):
                try:
                    res = dwm(
                        ctypes.c_void_p(hwnd),
                        ctypes.c_uint(attr),
                        ctypes.byref(dark),
                        ctypes.sizeof(dark),
                    )
                    if res == 0:
                        break
                except Exception:
                    continue
            ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(hwnd), 0, 0, 0, 0, 0, 0x0027)
            try:
                ctypes.windll.user32.SendMessageW(ctypes.c_void_p(hwnd), 0x0086, 0, 0)
                ctypes.windll.user32.SendMessageW(ctypes.c_void_p(hwnd), 0x0086, 1, 0)
            except Exception:
                pass
            try:
                ctypes.windll.user32.RedrawWindow(ctypes.c_void_p(hwnd), None, None, 0x0585)
            except Exception:
                pass
        except Exception:
            pass

    def _toggle_theme(self) -> None:
        self.theme_name = "light" if self.theme_name == "dark" else "dark"
        self.presets_data["ui_theme"] = self.theme_name
        try:
            save_presets(self.presets_data)
        except Exception:
            pass
        self._apply_theme()
        self._sync_windows_titlebar()

    def _configure_ttk_styles(self) -> None:
        t = self.T
        style = self._style

        self.option_add("*TCombobox*Listbox.background", t["raised"])
        self.option_add("*TCombobox*Listbox.foreground", t["text_primary"])
        self.option_add("*TCombobox*Listbox.selectBackground", t["listbox_sel_bg"])
        self.option_add("*TCombobox*Listbox.selectForeground", t["listbox_sel_fg"])
        self.option_add("*TCombobox*Listbox.font", self._font(9))

        style.configure(".", background=t["app"], foreground=t["text_primary"], font=self._font(9))
        style.configure("Card.TFrame", background=t["card"])
        style.configure("Tab.TFrame", background=t["app"])
        style.configure("Card.TLabel", background=t["card"], foreground=t["text_primary"], font=self._font(9))
        style.configure("Muted.TLabel", background=t["card"], foreground=t["text_muted"], font=self._font(9))
        style.configure("MutedMono.TLabel", background=t["card"], foreground=t["text_muted"], font=self._font(8, "mono"))
        style.configure("Section.TLabel", background=t["card"], foreground=t["text_primary"], font=self._font(9, "semibold"))

        style.configure(
            "TCheckbutton",
            background=t["card"],
            foreground=t["text_primary"],
            focuscolor=t["card"],
            indicatorsize=13,
            indicatormargin=[0, 0, 6, 0],
            upperbordercolor=t["border_strong"],
            lowerbordercolor=t["border_strong"],
            font=self._font(9),
        )
        style.map(
            "TCheckbutton",
            background=[("active", t["card"]), ("disabled", t["card"])],
            foreground=[("active", t["text_primary"]), ("disabled", t["disabled_fg"])],
            indicatorbackground=[("selected", t["accent"]), ("!selected", t["recessed"])],
            indicatorforeground=[("selected", t["accent_fg"]), ("!selected", t["recessed"])],
            upperbordercolor=[
                ("selected", t["accent"]),
                ("active", t["text_secondary"]),
                ("!selected", t["border_strong"]),
            ],
            lowerbordercolor=[
                ("selected", t["accent"]),
                ("active", t["text_secondary"]),
                ("!selected", t["border_strong"]),
            ],
        )

        style.configure(
            "Chrome.TCheckbutton",
            background=t["chrome"],
            foreground=t["text_primary"],
            focuscolor=t["chrome"],
            indicatorsize=13,
            indicatormargin=[0, 0, 6, 0],
            upperbordercolor=t["border_strong"],
            lowerbordercolor=t["border_strong"],
            font=self._font(9),
        )
        style.map(
            "Chrome.TCheckbutton",
            background=[("active", t["chrome"]), ("disabled", t["chrome"])],
            foreground=[("active", t["text_primary"]), ("disabled", t["disabled_fg"])],
            indicatorbackground=[("selected", t["accent"]), ("!selected", t["recessed"])],
            indicatorforeground=[("selected", t["accent_fg"]), ("!selected", t["recessed"])],
            upperbordercolor=[
                ("selected", t["accent"]),
                ("active", t["text_secondary"]),
                ("!selected", t["border_strong"]),
            ],
            lowerbordercolor=[
                ("selected", t["accent"]),
                ("active", t["text_secondary"]),
                ("!selected", t["border_strong"]),
            ],
        )

        style.configure(
            "TCombobox",
            fieldbackground=t["raised"],
            background=t["raised"],
            foreground=t["text_primary"],
            bordercolor=t["border_strong"],
            lightcolor=t["raised"],
            darkcolor=t["raised"],
            arrowcolor=t["text_secondary"],
            insertcolor=t["text_primary"],
            padding=(6, 2),
            font=self._font(9),
        )
        style.map(
            "TCombobox",
            fieldbackground=[
                ("readonly", t["raised"]),
                ("disabled", t["disabled_bg"]),
                ("!disabled", t["raised"]),
            ],
            background=[
                ("active", t["hover"]),
                ("readonly", t["raised"]),
                ("disabled", t["disabled_bg"]),
            ],
            foreground=[
                ("readonly", t["text_primary"]),
                ("disabled", t["disabled_fg"]),
                ("!disabled", t["text_primary"]),
            ],
            bordercolor=[
                ("focus", t["accent"]),
                ("hover", t["text_muted"]),
                ("!focus", t["border_strong"]),
            ],
            arrowcolor=[
                ("disabled", t["disabled_fg"]),
                ("active", t["text_primary"]),
                ("!disabled", t["text_secondary"]),
            ],
            selectbackground=[("readonly", t["raised"])],
            selectforeground=[("readonly", t["text_primary"])],
        )

        style.configure(
            "TEntry",
            fieldbackground=t["raised"],
            background=t["raised"],
            foreground=t["text_primary"],
            bordercolor=t["border_strong"],
            lightcolor=t["raised"],
            darkcolor=t["raised"],
            insertcolor=t["text_primary"],
            padding=(6, 2),
            font=self._font(9),
        )
        style.map(
            "TEntry",
            fieldbackground=[("disabled", t["disabled_bg"]), ("!disabled", t["raised"])],
            bordercolor=[("focus", t["accent"]), ("!focus", t["border_strong"])],
            foreground=[("disabled", t["disabled_fg"]), ("!disabled", t["text_primary"])],
        )

        for cmb in self._comboboxes:
            try:
                pop = self.tk.call("ttk::combobox::PopdownWindow", str(cmb))
                lb = f"{pop}.f.l"
                self.tk.call(
                    lb,
                    "configure",
                    "-background",
                    t["raised"],
                    "-foreground",
                    t["text_primary"],
                    "-selectbackground",
                    t["listbox_sel_bg"],
                    "-selectforeground",
                    t["listbox_sel_fg"],
                )
            except Exception:
                pass

    # ---- Flat Primitive Helpers ----

    def _reg_frame(self, frame: tk.Widget, bg_key: str) -> tk.Widget:
        frame.configure(bg=self.T[bg_key])
        self._themed_frames.append((frame, bg_key))
        return frame

    def _make_card(
        self,
        parent: tk.Widget,
        padx: int = 10,
        pady: int = 8,
        border_key: str = "border",
    ) -> tk.Frame:
        t = self.T
        card = tk.Frame(
            parent,
            bg=t["card"],
            highlightthickness=1,
            highlightbackground=t[border_key],
            highlightcolor=t[border_key],
            bd=0,
            padx=padx,
            pady=pady,
        )
        self._themed_cards.append((card, border_key))
        return card

    def _set_card_border(self, card: tk.Frame, border_key: str) -> None:
        for i, (c, _) in enumerate(self._themed_cards):
            if c is card:
                self._themed_cards[i] = (card, border_key)
                break
        col = self.T[border_key]
        card.configure(highlightbackground=col, highlightcolor=col)

    def _make_hairline(
        self,
        parent: tk.Widget,
        color_key: str = "border",
        height: int = 1,
    ) -> tk.Frame:
        line = tk.Frame(parent, bg=self.T[color_key], height=height, bd=0, highlightthickness=0)
        self._themed_hairlines.append((line, color_key))
        return line

    def _make_label(
        self,
        parent: tk.Widget,
        text: str = "",
        bg_key: str = "card",
        fg_key: str = "text_primary",
        size: int = 9,
        role: str = "regular",
        **kwargs,
    ) -> tk.Label:
        lbl = tk.Label(
            parent,
            text=text,
            bg=self.T[bg_key],
            fg=self.T[fg_key],
            font=self._font(size, role),
            **kwargs,
        )
        self._themed_labels.append((lbl, bg_key, fg_key))
        return lbl

    def _set_label_fg(self, lbl: tk.Label, fg_key: str) -> None:
        for i, (widget, bg_key, _) in enumerate(self._themed_labels):
            if widget is lbl:
                self._themed_labels[i] = (widget, bg_key, fg_key)
                break
        lbl.configure(fg=self.T[fg_key])

    def _reg_bed(
        self,
        widget: tk.Widget,
        fg_key: str = "text_primary",
        border_key: str = "border",
        focus_key: str = "border_strong",
    ) -> tk.Widget:
        t = self.T
        cfg: Dict = {
            "bg": t["recessed"],
            "relief": "flat",
            "bd": 0,
            "highlightthickness": 1,
            "highlightbackground": t[border_key],
            "highlightcolor": t[focus_key],
        }
        if isinstance(widget, (tk.Text, tk.Listbox)):
            cfg["fg"] = t[fg_key]
        if isinstance(widget, tk.Text):
            cfg["insertbackground"] = t["text_primary"]
            cfg["selectbackground"] = t["listbox_sel_bg"]
            cfg["selectforeground"] = t["listbox_sel_fg"]
        if isinstance(widget, tk.Listbox):
            cfg["selectbackground"] = t["listbox_sel_bg"]
            cfg["selectforeground"] = t["listbox_sel_fg"]
        widget.configure(**cfg)
        self._themed_beds.append((widget, fg_key, border_key, focus_key))
        return widget

    def _reg_combobox(self, cmb: ttk.Combobox) -> ttk.Combobox:
        self._comboboxes.append(cmb)
        return cmb

    def _button_palette(self, variant: str, surface: str, hovered: bool, disabled: bool) -> Tuple[str, str, str]:
        t = self.T
        if disabled:
            return t["disabled_bg"], t["disabled_fg"], t["border"]
        if variant == "primary":
            return (t["btn_primary_hover"] if hovered else t["btn_primary_bg"]), t["btn_primary_fg"], t["btn_primary_bg"]
        if variant == "stop_rec":
            return (t["stop_rec_hover"] if hovered else t["stop_rec_bg"]), t["stop_rec_fg"], t["stop_rec_bg"]
        if variant == "secondary":
            return (t["hover"] if hovered else t["raised"]), t["text_primary"], t["border_strong"]
        if variant == "danger_ghost":
            return (t["hover"] if hovered else t["raised"]), t["danger"], t["border_strong"]
        if variant == "warning_queue":
            return (t["hover"] if hovered else t["raised"]), t["warning"], t["warning"]
        # Default ghost
        return (
            (t["hover"] if hovered else t[surface]),
            (t["text_primary"] if hovered else t["text_secondary"]),
            t["border"],
        )

    def _paint_btn(self, entry: Dict) -> None:
        btn = entry["btn"]
        wrap = entry["wrap"]
        disabled = str(btn["state"]) == "disabled"
        if disabled:
            entry["hovered"] = False
        bg, fg, border = self._button_palette(
            entry["variant"], entry["surface"], entry["hovered"], disabled
        )
        _, fg_h, _ = self._button_palette(entry["variant"], entry["surface"], True, False)
        bg_h, _, _ = self._button_palette(entry["variant"], entry["surface"], True, False)
        wrap.configure(bg=border)
        cfg: Dict = {
            "bg": bg,
            "fg": fg,
            "activebackground": bg_h,
            "activeforeground": fg_h,
            "disabledforeground": self.T["disabled_fg"],
            "cursor": "arrow" if disabled else "hand2",
        }
        btn.configure(**cfg)

    def _make_button(
        self,
        parent: tk.Widget,
        text: str,
        command: Callable[[], None],
        variant: str = "secondary",
        surface: str = "card",
        size: int = 9,
        role: str = "regular",
        padx: int = 10,
        pady: int = 4,
        state: str = "normal",
    ) -> Tuple[tk.Frame, tk.Button]:
        wrap = tk.Frame(parent, padx=1, pady=1, bd=0, highlightthickness=0)
        btn = tk.Button(
            wrap,
            text=text,
            command=command,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=self._font(size, role),
            padx=padx,
            pady=pady,
            state=state,
            takefocus=0,
        )
        btn.pack(fill="both", expand=True)
        entry = {"wrap": wrap, "btn": btn, "variant": variant, "surface": surface, "hovered": False}
        self._themed_buttons.append(entry)
        self._btn_registry_map[btn] = entry

        def _enter(_event: tk.Event, e: Dict = entry) -> None:
            if str(e["btn"]["state"]) == "disabled":
                return
            e["hovered"] = True
            self._paint_btn(e)

        def _leave(_event: tk.Event, e: Dict = entry) -> None:
            e["hovered"] = False
            self._paint_btn(e)

        btn.bind("<Enter>", _enter)
        btn.bind("<Leave>", _leave)
        self._paint_btn(entry)
        return wrap, btn

    def _make_menubutton(
        self,
        parent: tk.Widget,
        text: str,
        variant: str = "secondary",
        surface: str = "card",
        size: int = 9,
        role: str = "semibold",
        padx: int = 11,
        pady: int = 4,
    ) -> Tuple[tk.Frame, tk.Menubutton]:
        wrap = tk.Frame(parent, padx=1, pady=1, bd=0, highlightthickness=0)
        btn = tk.Menubutton(
            wrap,
            text=text,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=self._font(size, role),
            padx=padx,
            pady=pady,
            direction="below",
            indicatoron=False,
        )
        btn.pack(fill="both", expand=True)
        entry = {"wrap": wrap, "btn": btn, "variant": variant, "surface": surface, "hovered": False}
        self._themed_buttons.append(entry)
        self._btn_registry_map[btn] = entry

        def _enter(_event: tk.Event, e: Dict = entry) -> None:
            if str(e["btn"]["state"]) == "disabled":
                return
            e["hovered"] = True
            self._paint_btn(e)

        def _leave(_event: tk.Event, e: Dict = entry) -> None:
            e["hovered"] = False
            self._paint_btn(e)

        btn.bind("<Enter>", _enter)
        btn.bind("<Leave>", _leave)
        self._paint_btn(entry)
        return wrap, btn

    def _set_btn_variant(self, btn: tk.Widget, variant: str) -> None:
        entry = self._btn_registry_map.get(btn)
        if not entry:
            return
        entry["variant"] = variant
        self._paint_btn(entry)

    def _set_btn_state(self, btn: tk.Widget, state: str, text: Optional[str] = None) -> None:
        if text is not None:
            btn.configure(state=state, text=text)
        else:
            btn.configure(state=state)
        entry = self._btn_registry_map.get(btn)
        if entry:
            self._paint_btn(entry)

    def _apply_theme(self) -> None:
        t = self.T
        self.configure(bg=t["app"])
        self._configure_ttk_styles()

        for frame, bg_key in self._themed_frames:
            frame.configure(bg=t[bg_key])

        for card, border_key in self._themed_cards:
            card.configure(
                bg=t["card"],
                highlightbackground=t[border_key],
                highlightcolor=t[border_key],
            )

        for line, color_key in self._themed_hairlines:
            line.configure(bg=t[color_key])

        for lbl, bg_key, fg_key in self._themed_labels:
            lbl.configure(bg=t[bg_key], fg=t[fg_key])

        for widget, fg_key, border_key, focus_key in self._themed_beds:
            cfg: Dict = {
                "bg": t["recessed"],
                "highlightbackground": t[border_key],
                "highlightcolor": t[focus_key],
            }
            if isinstance(widget, (tk.Text, tk.Listbox)):
                cfg["fg"] = t[fg_key]
            if isinstance(widget, tk.Text):
                cfg["insertbackground"] = t["text_primary"]
                cfg["selectbackground"] = t["listbox_sel_bg"]
                cfg["selectforeground"] = t["listbox_sel_fg"]
            if isinstance(widget, tk.Listbox):
                cfg["selectbackground"] = t["listbox_sel_bg"]
                cfg["selectforeground"] = t["listbox_sel_fg"]
            widget.configure(**cfg)

        for scale in self._themed_scales:
            scale.configure(
                bg=t["card"],
                troughcolor=t["trough"],
                activebackground=t["accent"],
                fg=t["text_primary"],
            )

        if hasattr(self, "bitrate_slider"):
            self.bitrate_slider.configure(bg=t["card"])
            self._draw_bitrate_slider()

        if hasattr(self, "connect_menu"):
            self.connect_menu.configure(
                bg=t["raised"],
                fg=t["text_primary"],
                activebackground=t["accent"],
                activeforeground=t["accent_fg"],
                disabledforeground=t["disabled_fg"],
            )

        if hasattr(self, "btn_theme_toggle"):
            self.btn_theme_toggle.configure(text="Light" if self.theme_name == "dark" else "Dark")

        if hasattr(self, "btn_record"):
            self._set_btn_variant(self.btn_record, "stop_rec" if self._is_recording_ui else "primary")

        if hasattr(self, "lbl_status"):
            self._set_label_fg(self.lbl_status, self._status_active_tone)

        for entry in self._themed_buttons:
            self._paint_btn(entry)

        self._paint_nav_tabs()
        self._paint_ed_subtabs()
        self._paint_connection_badge()
        self._paint_thermal_state()
        self._paint_queue_button()
        self._ed_update_mode_badge()
        self._paint_guide_rows()

        if hasattr(self, "lbl_enc_hint"):
            self._set_label_fg(self.lbl_enc_hint, self._enc_hint_tone)
        if hasattr(self, "lbl_guide_shortcut_status"):
            self._set_label_fg(self.lbl_guide_shortcut_status, self._guide_shortcut_tone)

        if hasattr(self, "ed_canvas") and self._ed_preview_photo is None:
            self._ed_draw_empty_canvas()

        if hasattr(self, "ed_timeline"):
            self._ed_draw_timeline()
            inp_str = self.var_ed_input.get().strip()
            if inp_str:
                inp = Path(inp_str)
                if inp.is_file():
                    self._ed_render_waveform_async(inp)

    # ---- Vars & UI Assembly ----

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
        self.var_bitrate_display = tk.StringVar(value="16 Mbps")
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
            value=self.presets_data.get("gdrive_remote", "gdrive:KurayamiRec")
        )
        default_out = str((BASE_DIR / self.presets_data.get("output_dir", "recordings")).resolve())
        self.var_out_dir = tk.StringVar(value=default_out)
        self.var_status = tk.StringVar(value="Idle — ready (F9 start/stop)")

        # Studio Options
        self.var_hotkeys_beep = tk.BooleanVar(value=bool(self.presets_data.get("enable_hotkeys_beep", True)))
        self.var_show_temp_hud = tk.BooleanVar(value=bool(self.presets_data.get("show_temp_hud_laptop", False)))
        self.var_show_startup_guide = tk.BooleanVar(value=bool(self.presets_data.get("show_startup_guide", True)))
        self.var_highlight_sec = tk.StringVar(value="30")
        self.var_replay_only = tk.BooleanVar(value=False)
        self.var_record_mic = tk.BooleanVar(value=False)
        self.var_mic_device = tk.StringVar(value="")
        self.var_mic_mode_label = tk.StringVar(value=MIC_MODE_LABELS["mix"])

        # Lossless Trimmer vars
        self.var_ed_input = tk.StringVar(value="")
        self.var_ed_output = tk.StringVar(value="")
        self.var_ed_merge_segs = tk.BooleanVar(value=True)
        self.var_ed_timecode = tk.StringVar(value="00:00:00.00 / 00:00:00.00 · 0 seg · I start · O end · S split")
        self.var_ed_mode_badge = tk.StringVar(value="Lossless instant copy · 0% quality loss")
        self.var_ed_status = tk.StringVar(value="Load a video or click Load Last Rec")

        self.var_bitrate.trace_add("write", lambda *_: self._sync_bitrate_display())
        self._sync_bitrate_display()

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

    def _sync_bitrate_display(self) -> None:
        try:
            self.var_bitrate_display.set(f"{int(self.var_bitrate.get())} Mbps")
        except Exception:
            self.var_bitrate_display.set("-- Mbps")
        if hasattr(self, "bitrate_slider"):
            self._draw_bitrate_slider()

    def _bitrate_slider_set_from_x(self, x: int) -> None:
        w = max(1, self.bitrate_slider.winfo_width())
        pad = 8
        span = max(1, w - pad * 2)
        frac = max(0.0, min(1.0, (x - pad) / float(span)))
        val = int(round(4 + frac * (50 - 4)))
        val = max(4, min(50, val))
        if int(self.var_bitrate.get()) != val:
            self.var_bitrate.set(val)
        else:
            self._draw_bitrate_slider()

    def _draw_bitrate_slider(self) -> None:
        c = self.bitrate_slider
        t = self.T
        c.delete("all")
        w = max(40, c.winfo_width() if c.winfo_width() > 20 else 300)
        h = max(16, c.winfo_height() if c.winfo_height() > 10 else 18)
        mid_y = h // 2
        pad = 8
        span = max(1, w - pad * 2)
        try:
            val = int(self.var_bitrate.get())
        except Exception:
            val = 16
        val = max(4, min(50, val))
        frac = (val - 4) / float(50 - 4)
        tx = int(pad + frac * span)

        c.create_rectangle(pad, mid_y - 2, w - pad, mid_y + 2, fill=t["trough"], outline=t["border_strong"], width=1)
        if tx > pad:
            c.create_rectangle(pad, mid_y - 2, tx, mid_y + 2, fill=t["accent"], outline="")
        c.create_rectangle(tx - 6, mid_y - 7, tx + 6, mid_y + 7, fill=t["accent"], outline=t["card"], width=1)

    def _build_ui(self) -> None:
        self._build_chrome_bar()

        self.view_container = tk.Frame(self, bd=0, highlightthickness=0)
        self._reg_frame(self.view_container, "app")
        self.view_container.pack(fill="both", expand=True)

        self.view_recorder = tk.Frame(self.view_container, bd=0, highlightthickness=0)
        self._reg_frame(self.view_recorder, "app")
        self.view_editor = tk.Frame(self.view_container, bd=0, highlightthickness=0)
        self._reg_frame(self.view_editor, "app")
        self.view_guide = tk.Frame(self.view_container, bd=0, highlightthickness=0)
        self._reg_frame(self.view_guide, "app")

        self._build_recorder_view(self.view_recorder)
        self._build_editor_view(self.view_editor)
        self._build_guide_view(self.view_guide)

    def _build_chrome_bar(self) -> None:
        chrome = tk.Frame(self, bd=0, highlightthickness=0, height=40)
        self._reg_frame(chrome, "chrome")
        chrome.pack(fill="x")
        chrome.pack_propagate(False)

        inner = tk.Frame(chrome, bd=0, highlightthickness=0)
        self._reg_frame(inner, "chrome")
        inner.pack(fill="both", expand=True, padx=14)

        # Left: wordmark + v3.3 mono chip + segmented view switcher
        left = tk.Frame(inner, bd=0, highlightthickness=0)
        self._reg_frame(left, "chrome")
        left.pack(side="left", fill="y")

        if self._brand_icon_photo is not None:
            icon_lbl = tk.Label(left, image=self._brand_icon_photo, bd=0, highlightthickness=0)
            self._reg_frame(icon_lbl, "chrome")
            icon_lbl.pack(side="left", padx=(0, 7))

        self._make_label(
            left,
            text="KurayamiRec",
            bg_key="chrome",
            fg_key="text_primary",
            size=11,
            role="semibold",
        ).pack(side="left", padx=(0, 8))

        ver_wrap = tk.Frame(left, bd=0, highlightthickness=1)
        self._reg_bed(ver_wrap, border_key="border_strong", focus_key="border_strong")
        ver_wrap.pack(side="left", padx=(0, 14))
        self._make_label(
            ver_wrap,
            text="v3.3",
            bg_key="recessed",
            fg_key="text_secondary",
            size=8,
            role="mono",
            padx=6,
            pady=1,
        ).pack()

        rail = tk.Frame(left, bd=0, highlightthickness=1, padx=2, pady=2)
        self._reg_bed(rail, border_key="border_strong", focus_key="border_strong")
        rail.pack(side="left")

        for key, label_txt in (
            ("recorder", "Recorder"),
            ("editor", "Lossless Trimmer"),
            ("guide", "Setup Guide"),
        ):
            tab_box = tk.Frame(rail, bd=0, highlightthickness=0)
            tab_lbl = tk.Label(
                tab_box,
                text=label_txt,
                font=self._font(9, "regular"),
                padx=12,
                pady=3,
                cursor="hand2",
            )
            tab_lbl.pack(fill="both", expand=True)
            trace_bar = tk.Frame(tab_box, height=2, bd=0, highlightthickness=0)
            trace_bar.pack(fill="x")
            tab_box.pack(side="left", padx=1)

            entry = {"box": tab_box, "lbl": tab_lbl, "bar": trace_bar, "hovered": False}
            self._nav_tabs[key] = entry

            tab_lbl.bind("<Button-1>", lambda _e, k=key: self._switch_view(k))
            trace_bar.bind("<Button-1>", lambda _e, k=key: self._switch_view(k))
            tab_lbl.bind("<Enter>", lambda _e, k=key: self._on_nav_hover(k, True))
            tab_lbl.bind("<Leave>", lambda _e, k=key: self._on_nav_hover(k, False))

        # Right: theme switch + connection badge + optional phone temp/battery HUD
        right = tk.Frame(inner, bd=0, highlightthickness=0)
        self._reg_frame(right, "chrome")
        right.pack(side="right", fill="y")

        theme_wrap, self.btn_theme_toggle = self._make_button(
            right,
            text="Light",
            command=self._toggle_theme,
            variant="ghost",
            surface="chrome",
            size=8,
            role="semibold",
            padx=10,
            pady=3,
        )
        theme_wrap.pack(side="right", pady=7)

        self.conn_badge_wrap = tk.Frame(right, bd=0, highlightthickness=1)
        self.conn_badge_wrap.pack(side="right", padx=(0, 8), pady=7)
        self.lbl_device_badge = tk.Label(
            self.conn_badge_wrap,
            text="Checking USB",
            font=self._font(8, "mono"),
            padx=9,
            pady=3,
        )
        self.lbl_device_badge.pack()

        self.temp_hud_wrap = tk.Frame(right, bd=0, highlightthickness=1, cursor="hand2")
        self.lbl_temp_hud = tk.Label(
            self.temp_hud_wrap,
            text="Phone --% · --.-°C",
            font=self._font(8, "mono"),
            padx=9,
            pady=3,
            cursor="hand2",
        )
        self.lbl_temp_hud.pack()
        self.temp_hud_wrap.bind("<Button-1>", lambda *_: self._fetch_phone_temp_once())
        self.lbl_temp_hud.bind("<Button-1>", lambda *_: self._fetch_phone_temp_once())

        self._make_hairline(self, "border", height=1).pack(fill="x")

    def _on_nav_hover(self, key: str, hovered: bool) -> None:
        self._nav_tabs[key]["hovered"] = hovered
        self._paint_nav_tabs()

    def _paint_nav_tabs(self) -> None:
        t = self.T
        for key, entry in self._nav_tabs.items():
            active = key == self.active_view
            hovered = entry["hovered"]
            if active:
                bg = t["raised"]
                fg = t["text_primary"]
                bar = t["accent"]
                font = self._font(9, "semibold")
            elif hovered:
                bg = t["hover"]
                fg = t["text_primary"]
                bar = t["hover"]
                font = self._font(9, "regular")
            else:
                bg = t["recessed"]
                fg = t["text_secondary"]
                bar = t["recessed"]
                font = self._font(9, "regular")
            entry["box"].configure(bg=bg)
            entry["lbl"].configure(bg=bg, fg=fg, font=font)
            entry["bar"].configure(bg=bar)

    def _switch_view(self, name: str, cached_devices: Optional[List[AdbDevice]] = None) -> None:
        if name not in ("recorder", "editor", "guide"):
            name = "recorder"
        self.active_view = name
        for view in (self.view_recorder, self.view_editor, self.view_guide):
            view.pack_forget()
        if name == "recorder":
            self.view_recorder.pack(fill="both", expand=True)
        elif name == "editor":
            self.view_editor.pack(fill="both", expand=True)
            self.after(20, self._ed_draw_timeline)
        else:
            self.view_guide.pack(fill="both", expand=True)
            self._guide_run_checks(cached_devices=cached_devices)
        self._paint_nav_tabs()

    def _bind_editor_keys(self) -> None:
        def _on_key(event: tk.Event) -> None:
            if self.active_view != "editor":
                return
            if isinstance(event.widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox)):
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

    # ---- View 1: Recorder ----

    def _build_recorder_view(self, parent: tk.Frame) -> None:
        # Pinned bottom action dock (pack bottom first so it never clips)
        self._build_recorder_dock(parent)

        body = tk.Frame(parent, bd=0, highlightthickness=0)
        self._reg_frame(body, "app")
        body.pack(fill="both", expand=True, padx=14, pady=6)

        # Device & Connect card
        self.dev_card = self._make_card(body, padx=10, pady=5)
        self.dev_card.pack(fill="x", pady=(0, 6))

        self._make_label(self.dev_card, text="Phone", bg_key="card", fg_key="text_secondary").pack(side="left")
        self.cmb_device = self._reg_combobox(
            ttk.Combobox(self.dev_card, textvariable=self.var_device, state="readonly", width=38)
        )
        self.cmb_device.pack(side="left", padx=8, fill="x", expand=True)

        refresh_wrap, _ = self._make_button(
            self.dev_card, text="Refresh", command=self.refresh_devices, variant="secondary", padx=10, pady=3
        )
        refresh_wrap.pack(side="left", padx=(0, 6))

        connect_wrap, self.btn_connect_menu = self._make_menubutton(
            self.dev_card,
            text="Wireless / Connect ▾",
            variant="secondary",
            padx=11,
            pady=3,
        )
        self.connect_menu = tk.Menu(
            self.btn_connect_menu,
            tearoff=0,
            font=self._font(9),
            postcommand=self._refresh_connect_menu_labels,
        )
        self.connect_menu.add_command(
            label="Auto connect wireless (no IP needed)",
            command=self._smart_auto_connect_clicked,
        )
        self.connect_menu.add_command(
            label="Switch USB to wireless (cable plugged in)",
            command=self._switch_to_wifi_clicked,
        )
        self.connect_menu.add_separator()
        self.connect_menu.add_command(
            label="Connect phone hotspot (offline)",
            command=self._connect_hotspot_only_clicked,
        )
        self.connect_menu.add_command(
            label="Disconnect wireless ADB",
            command=self._disconnect_wireless_clicked,
        )
        self.connect_menu.add_separator()
        self.connect_menu.add_command(
            label="Advanced: set IP manually...",
            command=self._prompt_router_ip,
        )
        self.btn_connect_menu.configure(menu=self.connect_menu)
        connect_wrap.pack(side="left")

        # Inline Thermal Warning bar (hidden unless warm/hot)
        self.thermal_banner = self._make_card(body, padx=10, pady=5, border_key="warning")
        self.lbl_thermal_warn = self._make_label(
            self.thermal_banner,
            text="",
            bg_key="card",
            fg_key="warning",
            size=9,
            role="semibold",
            anchor="w",
        )
        self.lbl_thermal_warn.pack(side="left", fill="x", expand=True)

        dismiss_wrap, _ = self._make_button(
            self.thermal_banner,
            text="Dismiss",
            command=lambda: self.thermal_banner.pack_forget(),
            variant="ghost",
            size=8,
            padx=8,
            pady=2,
        )
        dismiss_wrap.pack(side="right", padx=(6, 0))

        cool_wrap, _ = self._make_button(
            self.thermal_banner,
            text="Switch to Cool (1280px)",
            command=self._switch_to_cool_preset,
            variant="warning_queue",
            size=8,
            role="semibold",
            padx=9,
            pady=2,
        )
        cool_wrap.pack(side="right")

        # Quality Preset & Encoding card
        enc_card = self._make_card(body, padx=12, pady=4)
        enc_card.pack(fill="x", pady=(0, 5))

        p_top = tk.Frame(enc_card, bd=0, highlightthickness=0)
        self._reg_frame(p_top, "card")
        p_top.pack(fill="x")

        self._make_label(p_top, text="Quality preset", bg_key="card", fg_key="text_secondary").pack(side="left")
        self.cmb_preset = self._reg_combobox(
            ttk.Combobox(p_top, textvariable=self.var_preset_label, values=[], state="readonly", width=30)
        )
        self.cmb_preset.pack(side="left", padx=6)
        self.cmb_preset.bind("<<ComboboxSelected>>", lambda *_: self._on_preset_label_selected())

        save_p_wrap, _ = self._make_button(
            p_top, text="Save Preset", command=self._save_current_preset, variant="secondary", size=8, padx=9, pady=3
        )
        save_p_wrap.pack(side="left", padx=(2, 14))

        self._make_label(p_top, text="Mode", bg_key="card", fg_key="text_secondary").pack(side="left")
        self.cmb_opt = self._reg_combobox(
            ttk.Combobox(
                p_top,
                textvariable=self.var_opt_label,
                values=list(OPT_LABELS.values()),
                state="readonly",
                width=30,
            )
        )
        self.cmb_opt.pack(side="left", padx=(6, 0), fill="x", expand=True)
        self.cmb_opt.bind("<<ComboboxSelected>>", lambda *_: self._on_optimization_mode_changed())

        ttk.Label(enc_card, textvariable=self.var_preset_hint, style="MutedMono.TLabel").pack(anchor="w", pady=(1, 0))
        self._refresh_preset_dropdown()

        self._make_hairline(enc_card, "border").pack(fill="x", pady=3)

        grid_box = tk.Frame(enc_card, bd=0, highlightthickness=0)
        self._reg_frame(grid_box, "card")
        grid_box.pack(fill="x")
        grid_box.columnconfigure(1, weight=1)
        grid_box.columnconfigure(3, weight=1)

        ttk.Label(grid_box, text="Max size (0 = native)", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=1)
        self._reg_combobox(
            ttk.Combobox(grid_box, textvariable=self.var_max_size, values=["0", "1920", "1600", "1280", "720"], width=14)
        ).grid(row=0, column=1, sticky="w", padx=8, pady=1)

        ttk.Label(grid_box, text="Max FPS", style="Card.TLabel").grid(row=0, column=2, sticky="w", pady=1)
        self._reg_combobox(
            ttk.Combobox(grid_box, textvariable=self.var_fps, values=["30", "60", "90", "120"], width=14)
        ).grid(row=0, column=3, sticky="w", padx=8, pady=1)

        ttk.Label(grid_box, text="Video bitrate", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=1)
        br_frame = tk.Frame(grid_box, bd=0, highlightthickness=0)
        self._reg_frame(br_frame, "card")
        br_frame.grid(row=1, column=1, columnspan=3, sticky="ew", padx=8, pady=1)

        self.bitrate_slider = tk.Canvas(
            br_frame,
            height=18,
            bg=self.T["card"],
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self.bitrate_slider.pack(side="left", fill="x", expand=True)
        self.bitrate_slider.bind("<Button-1>", lambda e: self._bitrate_slider_set_from_x(e.x))
        self.bitrate_slider.bind("<B1-Motion>", lambda e: self._bitrate_slider_set_from_x(e.x))
        self.bitrate_slider.bind("<Configure>", lambda *_: self._draw_bitrate_slider())
        self._draw_bitrate_slider()

        self._make_label(
            br_frame,
            text="",
            bg_key="card",
            fg_key="text_primary",
            size=9,
            role="mono",
            width=8,
            anchor="e",
            textvariable=self.var_bitrate_display,
        ).pack(side="left", padx=(8, 0))

        ttk.Label(grid_box, text="Video codec", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=1)
        self._reg_combobox(
            ttk.Combobox(grid_box, textvariable=self.var_vcodec, values=["h264", "h265", "av1"], state="readonly", width=14)
        ).grid(row=2, column=1, sticky="w", padx=8, pady=1)

        ttk.Label(grid_box, text="Orientation lock", style="Card.TLabel").grid(row=2, column=2, sticky="w", pady=1)
        self._reg_combobox(
            ttk.Combobox(grid_box, textvariable=self.var_orient, values=["@270", "@90", "@0", "auto"], state="readonly", width=14)
        ).grid(row=2, column=3, sticky="w", padx=8, pady=1)

        ttk.Label(grid_box, text="Container", style="Card.TLabel").grid(row=3, column=0, sticky="w", pady=1)
        self._reg_combobox(
            ttk.Combobox(grid_box, textvariable=self.var_container, values=["mkv", "mp4"], state="readonly", width=14)
        ).grid(row=3, column=1, sticky="w", padx=8, pady=1)

        ttk.Label(grid_box, text="Keyframe interval (s)", style="Card.TLabel").grid(row=3, column=2, sticky="w", pady=1)
        self._reg_combobox(
            ttk.Combobox(grid_box, textvariable=self.var_iframe, values=["0", "1", "2", "5"], width=14)
        ).grid(row=3, column=3, sticky="w", padx=8, pady=1)

        ttk.Label(grid_box, text="Audio codec", style="Card.TLabel").grid(row=4, column=0, sticky="w", pady=1)
        self._reg_combobox(
            ttk.Combobox(grid_box, textvariable=self.var_acodec, values=["auto", "opus", "aac", "flac"], state="readonly", width=14)
        ).grid(row=4, column=1, sticky="w", padx=8, pady=1)

        ttk.Label(grid_box, text="Audio bitrate (kbps)", style="Card.TLabel").grid(row=4, column=2, sticky="w", pady=1)
        self._reg_combobox(
            ttk.Combobox(grid_box, textvariable=self.var_abitrate, values=["128", "192", "256", "320"], width=14)
        ).grid(row=4, column=3, sticky="w", padx=8, pady=1)

        chk1 = tk.Frame(grid_box, bd=0, highlightthickness=0)
        self._reg_frame(chk1, "card")
        chk1.grid(row=5, column=0, columnspan=4, sticky="w", pady=(2, 0))
        ttk.Checkbutton(chk1, text="No preview window (saves battery/CPU)", variable=self.var_headless).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(chk1, text="Convert to MP4 when done", variable=self.var_remux).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(chk1, text="Auto-reconnect on drop", variable=self.var_auto_reconnect).pack(side="left")

        chk2 = tk.Frame(grid_box, bd=0, highlightthickness=0)
        self._reg_frame(chk2, "card")
        chk2.grid(row=6, column=0, columnspan=4, sticky="w", pady=0)
        ttk.Checkbutton(chk2, text="Record game sound", variable=self.var_audio).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(chk2, text="Hear game on phone too", variable=self.var_audio_dup).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(chk2, text="Keep screen awake", variable=self.var_stay_awake).pack(side="left")

        chk3 = tk.Frame(grid_box, bd=0, highlightthickness=0)
        self._reg_frame(chk3, "card")
        chk3.grid(row=7, column=0, columnspan=4, sticky="w", pady=0)
        ttk.Checkbutton(chk3, text="Low-lag mode (record only)", variable=self.var_low_lag_record_only).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(chk3, text="Upscale 720p to 1080p landscape (fast)", variable=self.var_upscale_720p).pack(side="left")

        # Collapsible Advanced drawer
        adv_toggle_row = tk.Frame(grid_box, bd=0, highlightthickness=0)
        self._reg_frame(adv_toggle_row, "card")
        adv_toggle_row.grid(row=8, column=0, columnspan=4, sticky="w", pady=(2, 0))
        adv_btn_wrap, self.btn_adv_toggle = self._make_button(
            adv_toggle_row,
            text="▸ Advanced (Router IP, HW encoder, bitrate mode & command preview)",
            command=self._toggle_advanced_panel,
            variant="ghost",
            size=8,
            role="semibold",
            padx=8,
            pady=2,
        )
        adv_btn_wrap.pack(side="left")

        self.adv_panel = tk.Frame(grid_box, bd=0, highlightthickness=1, padx=10, pady=5)
        self._reg_bed(self.adv_panel, border_key="border", focus_key="border")

        adv_r1 = tk.Frame(self.adv_panel, bd=0, highlightthickness=0)
        self._reg_frame(adv_r1, "recessed")
        adv_r1.pack(fill="x", pady=(0, 3))

        self._make_label(adv_r1, text="Router IP", bg_key="recessed", fg_key="text_secondary").pack(side="left")
        ttk.Entry(adv_r1, textvariable=self.var_saved_router_ip, width=18).pack(side="left", padx=6)
        save_ip_wrap, _ = self._make_button(
            adv_r1, text="Save IP", command=self._save_router_ip, variant="secondary", size=8, padx=8, pady=2
        )
        save_ip_wrap.pack(side="left", padx=(0, 16))
        self._make_label(adv_r1, text="Bitrate mode", bg_key="recessed", fg_key="text_secondary").pack(side="left")
        self._reg_combobox(
            ttk.Combobox(
                adv_r1,
                textvariable=self.var_bitrate_mode_label,
                values=list(BITRATE_MODE_LABELS.values()),
                state="readonly",
                width=26,
            )
        ).pack(side="left", padx=6)

        adv_r2 = tk.Frame(self.adv_panel, bd=0, highlightthickness=0)
        self._reg_frame(adv_r2, "recessed")
        adv_r2.pack(fill="x")

        self._make_label(adv_r2, text="HW encoder", bg_key="recessed", fg_key="text_secondary").pack(side="left")
        self.cmb_encoder = self._reg_combobox(
            ttk.Combobox(adv_r2, textvariable=self.var_video_encoder, values=[], width=30)
        )
        self.cmb_encoder.pack(side="left", padx=6)

        det_wrap, self.btn_detect_enc = self._make_button(
            adv_r2,
            text="Detect Encoders",
            command=self._detect_encoders_clicked,
            variant="secondary",
            size=8,
            role="semibold",
            padx=9,
            pady=2,
        )
        det_wrap.pack(side="left", padx=(0, 6))

        auto_enc_wrap, _ = self._make_button(
            adv_r2,
            text="Auto",
            command=lambda: self.var_video_encoder.set(""),
            variant="ghost",
            surface="recessed",
            size=8,
            padx=8,
            pady=2,
        )
        auto_enc_wrap.pack(side="left")

        self.lbl_enc_hint = self._make_label(
            self.adv_panel,
            text="Avoids software fallback such as c2.android.avc.encoder",
            bg_key="recessed",
            fg_key="text_muted",
            size=8,
            role="mono",
            anchor="w",
        )
        self.lbl_enc_hint.pack(fill="x", pady=(4, 0))

        self._make_label(
            self.adv_panel,
            text="Command preview (scrcpy flags)",
            bg_key="recessed",
            fg_key="text_muted",
            size=8,
            anchor="w",
        ).pack(anchor="w", pady=(6, 2))

        self.txt_cmd = tk.Text(
            self.adv_panel,
            height=2,
            font=self._font(8, "mono"),
            wrap="word",
            padx=6,
            pady=4,
        )
        self._reg_bed(self.txt_cmd, fg_key="text_secondary", border_key="border", focus_key="border_strong")
        self.txt_cmd.pack(fill="x")
        self.txt_cmd.configure(state="disabled")

        # Studio Options & Output / Google Drive card
        studio_card = self._make_card(body, padx=12, pady=4)
        studio_card.pack(fill="x", pady=(0, 5))

        row_opt1 = tk.Frame(studio_card, bd=0, highlightthickness=0)
        self._reg_frame(row_opt1, "card")
        row_opt1.pack(fill="x", pady=(0, 2))
        ttk.Checkbutton(
            row_opt1,
            text="Global hotkeys (F9 / F10) + beep",
            variable=self.var_hotkeys_beep,
            command=self._sync_hotkeys,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            row_opt1,
            text="Phone temp & battery HUD (laptop only)",
            variable=self.var_show_temp_hud,
            command=self._sync_temp_hud,
        ).pack(side="left", padx=(0, 14))
        ttk.Checkbutton(
            row_opt1,
            text="Replay buffer only (delete raw)",
            variable=self.var_replay_only,
        ).pack(side="left")

        row_mic = tk.Frame(studio_card, bd=0, highlightthickness=0)
        self._reg_frame(row_mic, "card")
        row_mic.pack(fill="x")
        ttk.Checkbutton(row_mic, text="Laptop mic", variable=self.var_record_mic).pack(side="left")
        self.cmb_mic = self._reg_combobox(ttk.Combobox(row_mic, textvariable=self.var_mic_device, width=30))
        self.cmb_mic.pack(side="left", padx=6, fill="x", expand=True)
        scan_mic_wrap, _ = self._make_button(
            row_mic, text="Scan Mics", command=self._scan_mics, variant="secondary", size=8, padx=9, pady=2
        )
        scan_mic_wrap.pack(side="left", padx=(0, 8))
        self._reg_combobox(
            ttk.Combobox(
                row_mic,
                textvariable=self.var_mic_mode_label,
                values=list(MIC_MODE_LABELS.values()),
                state="readonly",
                width=26,
            )
        ).pack(side="left")

        self._make_hairline(studio_card, "border").pack(fill="x", pady=3)

        row_local = tk.Frame(studio_card, bd=0, highlightthickness=0)
        self._reg_frame(row_local, "card")
        row_local.pack(fill="x", pady=(0, 2))
        self._make_label(row_local, text="Save to", bg_key="card", fg_key="text_secondary").pack(side="left")
        ttk.Entry(row_local, textvariable=self.var_out_dir).pack(side="left", padx=8, fill="x", expand=True)
        browse_wrap, _ = self._make_button(
            row_local, text="Browse", command=self._choose_out_dir, variant="secondary", size=8, padx=9, pady=2
        )
        browse_wrap.pack(side="left", padx=(0, 6))
        open_dir_wrap, _ = self._make_button(
            row_local, text="Open Folder", command=self._open_out_dir, variant="secondary", size=8, padx=9, pady=2
        )
        open_dir_wrap.pack(side="left")

        row_cloud = tk.Frame(studio_card, bd=0, highlightthickness=0)
        self._reg_frame(row_cloud, "card")
        row_cloud.pack(fill="x")
        ttk.Checkbutton(
            row_cloud,
            text="Use Google Drive only (0 MB on PC)",
            variable=self.var_gdrive_move,
        ).pack(side="left", padx=(0, 10))
        ttk.Entry(row_cloud, textvariable=self.var_gdrive_remote, width=18).pack(side="left", fill="x", expand=True)
        setup_gd_wrap, _ = self._make_button(
            row_cloud, text="Setup GDrive", command=self._launch_gdrive_setup, variant="secondary", size=8, role="semibold", padx=9, pady=2
        )
        setup_gd_wrap.pack(side="left", padx=(8, 4))
        upload_all_wrap, self.btn_upload_all = self._make_button(
            row_cloud, text="Upload / Flush Queue", command=self._upload_existing_clips, variant="secondary", size=8, padx=9, pady=2
        )
        upload_all_wrap.pack(side="left", padx=(0, 4))
        open_gd_wrap, _ = self._make_button(
            row_cloud, text="Open GDrive", command=self._open_gdrive_folder, variant="secondary", size=8, padx=8, pady=2
        )
        open_gd_wrap.pack(side="left")

        # Live Log card
        log_card = self._make_card(body, padx=10, pady=4)
        log_card.pack(fill="both", expand=True)
        self._make_label(log_card, text="Live log", bg_key="card", fg_key="text_muted", size=8).pack(anchor="w")
        self.txt_log = tk.Text(
            log_card,
            height=3,
            font=self._font(8, "mono"),
            wrap="word",
            padx=7,
            pady=4,
        )
        self._reg_bed(self.txt_log, fg_key="text_secondary", border_key="border", focus_key="border_strong")
        self.txt_log.pack(fill="both", expand=True, pady=(2, 0))
        self.txt_log.configure(state="disabled")

    def _build_recorder_dock(self, parent: tk.Frame) -> None:
        dock = tk.Frame(parent, bd=0, highlightthickness=0)
        self._reg_frame(dock, "chrome")
        dock.pack(side="bottom", fill="x")

        self._make_hairline(dock, "border", height=1).pack(fill="x")

        inner = tk.Frame(dock, bd=0, highlightthickness=0)
        self._reg_frame(inner, "chrome")
        inner.pack(fill="x", padx=14, pady=7)

        rec_wrap, self.btn_record = self._make_button(
            inner,
            text="Start Recording (F9)",
            command=self._toggle_recording,
            variant="primary",
            surface="chrome",
            size=9,
            role="semibold",
            padx=16,
            pady=4,
        )
        rec_wrap.pack(side="left")

        hl_wrap, self.btn_highlight = self._make_button(
            inner,
            text="Save Highlight (F10)",
            command=self._save_highlight_clicked,
            variant="secondary",
            surface="chrome",
            size=9,
            padx=11,
            pady=4,
            state="disabled",
        )
        hl_wrap.pack(side="left", padx=(8, 6))

        self._reg_combobox(
            ttk.Combobox(inner, textvariable=self.var_highlight_sec, values=["15", "30", "60", "90"], state="readonly", width=4)
        ).pack(side="left")
        self._make_label(
            inner,
            text="s",
            bg_key="chrome",
            fg_key="text_muted",
            size=9,
            role="mono",
        ).pack(side="left", padx=(4, 12))

        self.lbl_status = self._make_label(
            inner,
            text="",
            bg_key="chrome",
            fg_key="text_secondary",
            size=9,
            role="mono",
            anchor="e",
            textvariable=self.var_status,
        )
        self.lbl_status.pack(side="right", fill="x", expand=True)

    # ---- View 2: Lossless Trimmer ----

    def _build_editor_view(self, parent: tk.Frame) -> None:
        outer = tk.Frame(parent, bd=0, highlightthickness=0)
        self._reg_frame(outer, "app")
        outer.pack(fill="both", expand=True, padx=14, pady=6)

        # Top file bar
        top_bar = self._make_card(outer, padx=10, pady=5)
        top_bar.pack(fill="x", pady=(0, 6))

        self._make_label(top_bar, text="Video", bg_key="card", fg_key="text_secondary").pack(side="left")
        ttk.Entry(top_bar, textvariable=self.var_ed_input).pack(side="left", padx=8, fill="x", expand=True)

        open_v_wrap, _ = self._make_button(
            top_bar, text="Open Video", command=self._ed_browse_input, variant="secondary", size=8, padx=10, pady=2
        )
        open_v_wrap.pack(side="left", padx=(0, 6))

        last_rec_wrap, _ = self._make_button(
            top_bar, text="Load Last Rec", command=self._ed_load_last_recording, variant="secondary", size=8, role="semibold", padx=10, pady=2
        )
        last_rec_wrap.pack(side="left", padx=(0, 6))

        save_as_wrap, _ = self._make_button(
            top_bar, text="Save As", command=self._ed_browse_output, variant="secondary", size=8, padx=9, pady=2
        )
        save_as_wrap.pack(side="left")

        # 2-column workspace
        body = tk.Frame(outer, bd=0, highlightthickness=0)
        self._reg_frame(body, "app")
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        # LEFT PANE
        left = tk.Frame(body, bd=0, highlightthickness=0)
        self._reg_frame(left, "app")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))

        stage_card = self._make_card(left, padx=8, pady=6)
        stage_card.pack(fill="x", pady=(0, 6))

        self.ed_canvas = tk.Canvas(stage_card, width=480, height=270)
        self._reg_bed(self.ed_canvas, border_key="border", focus_key="border")
        self.ed_canvas.pack(anchor="center")
        self._ed_draw_empty_canvas()

        tl_wrap = tk.Frame(stage_card, bd=0, highlightthickness=0)
        self._reg_frame(tl_wrap, "card")
        tl_wrap.pack(fill="x", pady=(5, 2))

        self.ed_timeline = tk.Canvas(tl_wrap, height=48, cursor="sb_h_double_arrow")
        self._reg_bed(self.ed_timeline, border_key="border_strong", focus_key="accent")
        self.ed_timeline.pack(fill="x")
        self.ed_timeline.bind("<Button-1>", self._ed_timeline_drag)
        self.ed_timeline.bind("<B1-Motion>", self._ed_timeline_drag)
        self.ed_timeline.bind("<Configure>", lambda *_: self._ed_draw_timeline())

        self._make_label(
            stage_card,
            text="",
            bg_key="card",
            fg_key="text_secondary",
            size=8,
            role="mono",
            anchor="w",
            textvariable=self.var_ed_timecode,
        ).pack(fill="x", pady=(1, 4))

        # Transport row
        tr_row = tk.Frame(stage_card, bd=0, highlightthickness=0)
        self._reg_frame(tr_row, "card")
        tr_row.pack(fill="x", pady=(0, 3))

        for txt, delta in (("-5s", -5.0), ("-1s", -1.0), ("-0.1s", -0.1)):
            w_btn, _ = self._make_button(
                tr_row, text=txt, command=lambda d=delta: self._ed_nudge(d), variant="secondary", size=8, role="mono", padx=6, pady=2
            )
            w_btn.pack(side="left", padx=(0, 3))

        prev_wrap, _ = self._make_button(
            tr_row, text="Preview (Space)", command=self._ed_play_ffplay, variant="primary", size=8, role="semibold", padx=8, pady=2
        )
        prev_wrap.pack(side="left", padx=(2, 5))

        for txt, delta in (("+0.1s", 0.1), ("+1s", 1.0), ("+5s", 5.0)):
            w_btn, _ = self._make_button(
                tr_row, text=txt, command=lambda d=delta: self._ed_nudge(d), variant="secondary", size=8, role="mono", padx=6, pady=2
            )
            w_btn.pack(side="left", padx=(0, 3))

        snap_wrap, _ = self._make_button(
            tr_row, text="Snapshot PNG", command=self._ed_capture_snapshot, variant="secondary", size=8, padx=7, pady=2
        )
        snap_wrap.pack(side="right")

        # Cut toolbar
        cut_row = tk.Frame(stage_card, bd=0, highlightthickness=0)
        self._reg_frame(cut_row, "card")
        cut_row.pack(fill="x")

        for txt, cmd, variant in (
            ("Start [I]", self._ed_set_seg_start, "secondary"),
            ("End [O]", self._ed_set_seg_end, "secondary"),
            ("Split [S]", self._ed_split_segment, "secondary"),
            ("+ Segment", self._ed_add_segment, "secondary"),
            ("Delete", self._ed_delete_segment, "danger_ghost"),
            ("Auto-Trim 2s", self._ed_auto_trim_2s, "secondary"),
        ):
            w_btn, _ = self._make_button(
                cut_row, text=txt, command=cmd, variant=variant, size=8, padx=7, pady=2
            )
            w_btn.pack(side="left", padx=(0, 4))

        # Editor log card
        log_card = self._make_card(left, padx=8, pady=5)
        log_card.pack(fill="both", expand=True)
        self._make_label(log_card, text="Editor log", bg_key="card", fg_key="text_muted", size=8).pack(anchor="w")
        self.txt_ed_log = tk.Text(
            log_card,
            height=3,
            font=self._font(8, "mono"),
            wrap="word",
            padx=7,
            pady=4,
        )
        self._reg_bed(self.txt_ed_log, fg_key="text_secondary", border_key="border", focus_key="border_strong")
        self.txt_ed_log.pack(fill="both", expand=True, pady=(2, 0))
        self.txt_ed_log.configure(state="disabled")

        # RIGHT PANE (pack Export card bottom-first so it is always visible)
        right = tk.Frame(body, bd=0, highlightthickness=0)
        self._reg_frame(right, "app")
        right.grid(row=0, column=1, sticky="nsew")

        exp_card = self._make_card(right, padx=10, pady=6)
        exp_card.pack(side="bottom", fill="x")

        badge_wrap = tk.Frame(exp_card, bd=0, highlightthickness=1)
        self._reg_bed(badge_wrap, border_key="border_strong", focus_key="border_strong")
        badge_wrap.pack(fill="x", pady=(0, 5))
        self.lbl_mode_badge = self._make_label(
            badge_wrap,
            text="",
            bg_key="recessed",
            fg_key="positive",
            size=8,
            role="mono",
            anchor="w",
            padx=8,
            pady=3,
            textvariable=self.var_ed_mode_badge,
        )
        self.lbl_mode_badge.pack(fill="x")

        exp_btns = tk.Frame(exp_card, bd=0, highlightthickness=0)
        self._reg_frame(exp_btns, "card")
        exp_btns.pack(fill="x", pady=(0, 4))

        exp_wrap, self.btn_ed_export = self._make_button(
            exp_btns,
            text="Export Lossless",
            command=self._ed_run_export,
            variant="primary",
            size=9,
            role="semibold",
            padx=12,
            pady=4,
        )
        exp_wrap.pack(side="left", padx=(0, 6))

        ed_gd_wrap, self.btn_ed_gdrive = self._make_button(
            exp_btns,
            text="Upload GDrive",
            command=self._ed_upload_gdrive,
            variant="secondary",
            size=8,
            padx=9,
            pady=4,
        )
        ed_gd_wrap.pack(side="left", padx=(0, 6))

        reset_wrap, _ = self._make_button(
            exp_btns,
            text="Reset Cuts",
            command=self._ed_reset_filters,
            variant="ghost",
            size=8,
            padx=8,
            pady=4,
        )
        reset_wrap.pack(side="left")

        self.lbl_ed_status = self._make_label(
            exp_card,
            text="",
            bg_key="card",
            fg_key="text_muted",
            size=8,
            anchor="w",
            justify="left",
            wraplength=340,
            textvariable=self.var_ed_status,
        )
        self.lbl_ed_status.pack(fill="x")
        exp_card.bind(
            "<Configure>",
            lambda e: self.lbl_ed_status.configure(wraplength=max(200, e.width - 24)),
        )

        # Custom flat segmented sub-tabs card
        sub_card = self._make_card(right, padx=0, pady=0)
        sub_card.pack(fill="both", expand=True, pady=(0, 6))

        sub_header = tk.Frame(sub_card, bd=0, highlightthickness=0)
        self._reg_frame(sub_header, "card")
        sub_header.pack(fill="x")

        for key, title in (("cuts", "Cuts & Tracks"), ("clips", "Merge Clips")):
            box = tk.Frame(sub_header, bd=0, highlightthickness=0)
            lbl = tk.Label(box, text=title, font=self._font(9), padx=14, pady=5, cursor="hand2")
            lbl.pack(fill="x")
            bar = tk.Frame(box, height=2, bd=0, highlightthickness=0)
            bar.pack(fill="x")
            box.pack(side="left", fill="x", expand=True)

            entry = {"box": box, "lbl": lbl, "bar": bar, "hovered": False}
            self._ed_subtabs[key] = entry
            lbl.bind("<Button-1>", lambda _e, k=key: self._switch_ed_subtab(k))
            bar.bind("<Button-1>", lambda _e, k=key: self._switch_ed_subtab(k))
            lbl.bind("<Enter>", lambda _e, k=key: self._on_ed_subtab_hover(k, True))
            lbl.bind("<Leave>", lambda _e, k=key: self._on_ed_subtab_hover(k, False))

        self._make_hairline(sub_card, "border", height=1).pack(fill="x")

        self.sub_body = tk.Frame(sub_card, bd=0, highlightthickness=0)
        self._reg_frame(self.sub_body, "card")
        self.sub_body.pack(fill="both", expand=True, padx=10, pady=7)

        # Sub-panel 1: Cuts & Tracks
        self.panel_cuts = tk.Frame(self.sub_body, bd=0, highlightthickness=0)
        self._reg_frame(self.panel_cuts, "card")

        ttk.Label(self.panel_cuts, text="Cut segments", style="Section.TLabel").pack(anchor="w", pady=(0, 3))
        self.lst_segments = tk.Listbox(
            self.panel_cuts,
            height=6,
            font=self._font(8, "mono"),
            activestyle="none",
            exportselection=False,
        )
        self._reg_bed(self.lst_segments, fg_key="text_primary", border_key="border", focus_key="border_strong")
        self.lst_segments.pack(fill="x", pady=(0, 5))
        self.lst_segments.bind("<<ListboxSelect>>", self._ed_on_segment_selected)

        ttk.Checkbutton(
            self.panel_cuts,
            text="Merge all segments into 1 video",
            variable=self.var_ed_merge_segs,
        ).pack(anchor="w", pady=(0, 5))

        self._make_hairline(self.panel_cuts, "border").pack(fill="x", pady=(0, 5))

        ttk.Label(self.panel_cuts, text="Tracks / streams", style="Section.TLabel").pack(anchor="w", pady=(0, 3))
        self.tracks_frame = tk.Frame(self.panel_cuts, bd=0, highlightthickness=0)
        self._reg_frame(self.tracks_frame, "card")
        self.tracks_frame.pack(fill="both", expand=True)
        self.tracks_frame.bind("<Configure>", self._ed_on_tracks_resize)
        ttk.Label(self.tracks_frame, text="Open a video to inspect tracks.", style="Muted.TLabel").pack(anchor="w")

        # Sub-panel 2: Merge Clips
        self.panel_clips = tk.Frame(self.sub_body, bd=0, highlightthickness=0)
        self._reg_frame(self.panel_clips, "card")

        ttk.Label(self.panel_clips, text="Append clips after cut output", style="Section.TLabel").pack(anchor="w", pady=(0, 3))
        self.lst_clips = tk.Listbox(
            self.panel_clips,
            height=6,
            font=self._font(8, "mono"),
            activestyle="none",
            exportselection=False,
        )
        self._reg_bed(self.lst_clips, fg_key="text_primary", border_key="border", focus_key="border_strong")
        self.lst_clips.pack(fill="both", expand=True, pady=(0, 5))

        c_btns = tk.Frame(self.panel_clips, bd=0, highlightthickness=0)
        self._reg_frame(c_btns, "card")
        c_btns.pack(fill="x")
        for txt, cmd, variant in (
            ("+ Add Clip", self._ed_add_clip, "secondary"),
            ("Up", lambda: self._ed_move_clip(-1), "secondary"),
            ("Down", lambda: self._ed_move_clip(1), "secondary"),
            ("Remove", self._ed_remove_clip, "danger_ghost"),
        ):
            w_btn, _ = self._make_button(c_btns, text=txt, command=cmd, variant=variant, size=8, padx=8, pady=3)
            w_btn.pack(side="left", padx=(0, 4))

        self._switch_ed_subtab("cuts")

    def _on_ed_subtab_hover(self, key: str, hovered: bool) -> None:
        self._ed_subtabs[key]["hovered"] = hovered
        self._paint_ed_subtabs()

    def _paint_ed_subtabs(self) -> None:
        t = self.T
        for key, entry in self._ed_subtabs.items():
            active = key == self.active_ed_subtab
            hovered = entry["hovered"]
            if active:
                bg = t["raised"]
                fg = t["text_primary"]
                bar = t["accent"]
                font = self._font(9, "semibold")
            elif hovered:
                bg = t["hover"]
                fg = t["text_primary"]
                bar = t["border_strong"]
                font = self._font(9, "regular")
            else:
                bg = t["card"]
                fg = t["text_secondary"]
                bar = t["card"]
                font = self._font(9, "regular")
            entry["box"].configure(bg=bg)
            entry["lbl"].configure(bg=bg, fg=fg, font=font)
            entry["bar"].configure(bg=bar)

    def _switch_ed_subtab(self, key: str) -> None:
        self.active_ed_subtab = key
        self.panel_cuts.pack_forget()
        self.panel_clips.pack_forget()
        if key == "clips":
            self.panel_clips.pack(fill="both", expand=True)
        else:
            self.panel_cuts.pack(fill="both", expand=True)
        self._paint_ed_subtabs()

    def _ed_draw_empty_canvas(self) -> None:
        c = self.ed_canvas
        c.delete("all")
        cw = max(10, c.winfo_width() if c.winfo_width() > 20 else 480)
        ch = max(10, c.winfo_height() if c.winfo_height() > 20 else 270)
        c.create_text(
            cw // 2,
            ch // 2 - 10,
            text="No video loaded",
            fill=self.T["text_secondary"],
            font=self._font(11, "semibold"),
            justify="center",
        )
        c.create_text(
            cw // 2,
            ch // 2 + 16,
            text="Click Open Video or Load Last Rec to begin",
            fill=self.T["text_muted"],
            font=self._font(9),
            justify="center",
        )

    # ---- View 3: Setup Guide ----

    def _build_guide_view(self, parent: tk.Frame) -> None:
        # Pinned bottom dock
        dock = tk.Frame(parent, bd=0, highlightthickness=0)
        self._reg_frame(dock, "chrome")
        dock.pack(side="bottom", fill="x")

        self._make_hairline(dock, "border", height=1).pack(fill="x")

        dock_inner = tk.Frame(dock, bd=0, highlightthickness=0)
        self._reg_frame(dock_inner, "chrome")
        dock_inner.pack(fill="x", padx=18, pady=8)

        ttk.Checkbutton(
            dock_inner,
            text="Show guide on startup when not ready",
            variable=self.var_show_startup_guide,
            style="Chrome.TCheckbutton",
        ).pack(side="left")

        cont_wrap, _ = self._make_button(
            dock_inner,
            text="Continue to Recorder →",
            command=self._guide_continue,
            variant="primary",
            surface="chrome",
            size=9,
            role="semibold",
            padx=16,
            pady=4,
        )
        cont_wrap.pack(side="right")

        # Main body
        body = tk.Frame(parent, bd=0, highlightthickness=0)
        self._reg_frame(body, "app")
        body.pack(fill="both", expand=True, padx=18, pady=8)

        self._make_label(
            body,
            text="Setup Guide",
            bg_key="app",
            fg_key="text_primary",
            size=13,
            role="semibold",
            anchor="w",
        ).pack(fill="x")
        self._make_label(
            body,
            text="Verify your connection, choose storage mode, or add a Desktop shortcut before recording.",
            bg_key="app",
            fg_key="text_secondary",
            size=9,
            anchor="w",
        ).pack(fill="x", pady=(1, 7))

        # Live System Check card
        check_card = self._make_card(body, padx=12, pady=7)
        check_card.pack(fill="x", pady=(0, 6))

        chk_hdr = tk.Frame(check_card, bd=0, highlightthickness=0)
        self._reg_frame(chk_hdr, "card")
        chk_hdr.pack(fill="x")
        ttk.Label(chk_hdr, text="Live system check", style="Section.TLabel").pack(side="left")

        ref_chk_wrap, _ = self._make_button(
            chk_hdr,
            text="Refresh Checks",
            command=self._guide_run_checks,
            variant="secondary",
            size=8,
            padx=10,
            pady=2,
        )
        ref_chk_wrap.pack(side="right")

        self._make_hairline(check_card, "border").pack(fill="x", pady=(5, 4))

        for key, label_name in (
            ("scrcpy", "scrcpy & adb"),
            ("phone", "Connected phone"),
            ("ffmpeg", "FFmpeg"),
            ("rclone", "rclone / Google Drive"),
        ):
            row = tk.Frame(check_card, bd=0, highlightthickness=0)
            self._reg_frame(row, "card")
            row.pack(fill="x", pady=2)

            tag_wrap = tk.Frame(row, bd=0, highlightthickness=1)
            tag_wrap.pack(side="left", padx=(0, 10))
            tag_lbl = tk.Label(tag_wrap, text="Waiting", font=self._font(8, "mono"), width=9, pady=1)
            tag_lbl.pack()

            name_lbl = self._make_label(
                row,
                text=label_name,
                bg_key="card",
                fg_key="text_primary",
                size=9,
                role="semibold",
                width=20,
                anchor="w",
            )
            name_lbl.pack(side="left", padx=(0, 8))

            detail_lbl = self._make_label(
                row,
                text="Not checked yet",
                bg_key="card",
                fg_key="text_secondary",
                size=9,
                anchor="w",
            )
            detail_lbl.pack(side="left", fill="x", expand=True)

            self._guide_rows[key] = {
                "tag_wrap": tag_wrap,
                "tag_lbl": tag_lbl,
                "detail_lbl": detail_lbl,
                "state": "optional",
            }

        # Storage Mode & Quick Actions card
        gd_card = self._make_card(body, padx=12, pady=7)
        gd_card.pack(fill="x", pady=(0, 6))
        ttk.Label(gd_card, text="Storage mode & quick actions", style="Section.TLabel").pack(anchor="w", pady=(0, 4))

        gd_row = tk.Frame(gd_card, bd=0, highlightthickness=0)
        self._reg_frame(gd_row, "card")
        gd_row.pack(fill="x")
        ttk.Checkbutton(
            gd_row,
            text="Use Google Drive Only (auto-upload and delete local copy, 0 MB on PC)",
            variable=self.var_gdrive_move,
        ).pack(side="left")
        gd_btn_wrap, _ = self._make_button(
            gd_row,
            text="Setup Google Drive",
            command=self._guide_launch_gdrive_setup,
            variant="secondary",
            size=8,
            role="semibold",
            padx=11,
            pady=2,
        )
        gd_btn_wrap.pack(side="right")

        self._make_hairline(gd_card, "border").pack(fill="x", pady=5)

        sc_row = tk.Frame(gd_card, bd=0, highlightthickness=0)
        self._reg_frame(sc_row, "card")
        sc_row.pack(fill="x")
        self.lbl_guide_shortcut_status = self._make_label(
            sc_row,
            text="Pin KurayamiRec to your Windows Desktop for one-click launching",
            bg_key="card",
            fg_key="text_secondary",
            size=9,
            anchor="w",
        )
        self.lbl_guide_shortcut_status.pack(side="left", fill="x", expand=True)
        sc_btn_wrap, _ = self._make_button(
            sc_row,
            text="Create Desktop Shortcut",
            command=self._guide_make_shortcut,
            variant="secondary",
            size=8,
            padx=11,
            pady=2,
        )
        sc_btn_wrap.pack(side="right")

        # Quick Instructions card
        steps_card = self._make_card(body, padx=12, pady=7)
        steps_card.pack(fill="both", expand=True)
        ttk.Label(steps_card, text="Quick instructions", style="Section.TLabel").pack(anchor="w", pady=(0, 5))

        steps = [
            (
                "01",
                "Connect your phone (USB or wireless)",
                "Enable USB debugging, plug in your cable, and tap Allow on the phone. To go wireless, open Wireless / Connect and switch to Wi-Fi.",
            ),
            (
                "02",
                "Hotkeys and instant highlights (F9 / F10)",
                "Press F9 anywhere on Windows to start or stop recording with a beep. Press F10 while recording to save the last highlight clip.",
            ),
            (
                "03",
                "Laptop temperature HUD and microphone",
                "Enable the phone temp & battery HUD inside the Recorder tab (laptop interface only), or record a laptop mic mixed or on a separate track.",
            ),
            (
                "04",
                "Lossless Trimmer workspace",
                "Switch to Lossless Trimmer for waveform scrubbing, multi-segment cuts with I, O, and S, instant lossless copy export, snapshots, and clip merging.",
            ),
        ]
        self._guide_step_bodies.clear()
        for num, title, text in steps:
            item = tk.Frame(steps_card, bd=0, highlightthickness=0)
            self._reg_frame(item, "card")
            item.pack(fill="x", pady=(0, 4))

            idx_wrap = tk.Frame(item, bd=0, highlightthickness=1)
            self._reg_bed(idx_wrap, border_key="border_strong", focus_key="border_strong")
            idx_wrap.pack(side="left", anchor="n", padx=(0, 10), pady=1)
            self._make_label(
                idx_wrap,
                text=num,
                bg_key="recessed",
                fg_key="text_primary",
                size=8,
                role="mono",
                padx=6,
                pady=1,
            ).pack()

            txt_col = tk.Frame(item, bd=0, highlightthickness=0)
            self._reg_frame(txt_col, "card")
            txt_col.pack(side="left", fill="x", expand=True)

            self._make_label(
                txt_col,
                text=title,
                bg_key="card",
                fg_key="text_primary",
                size=9,
                role="semibold",
                anchor="w",
            ).pack(fill="x")
            body_lbl = self._make_label(
                txt_col,
                text=text,
                bg_key="card",
                fg_key="text_secondary",
                size=8,
                anchor="w",
                justify="left",
                wraplength=760,
            )
            body_lbl.pack(fill="x")
            self._guide_step_bodies.append(body_lbl)

        steps_card.bind("<Configure>", self._on_steps_card_resize)

    def _on_steps_card_resize(self, event: tk.Event) -> None:
        wrap = max(260, event.width - 84)
        for lbl in self._guide_step_bodies:
            lbl.configure(wraplength=wrap)

    def _paint_guide_rows(self) -> None:
        t = self.T
        for entry in self._guide_rows.values():
            state = entry["state"]
            tone_key = GUIDE_TAG_TONES.get(state, "text_muted")
            border_key = tone_key if tone_key in ("positive", "warning", "danger") else "border_strong"
            entry["tag_wrap"].configure(
                bg=t["raised"],
                highlightbackground=t[border_key],
                highlightcolor=t[border_key],
            )
            entry["tag_lbl"].configure(bg=t["raised"], fg=t[tone_key])

    def _set_guide_row_status(self, key: str, state: str, tag_text: str, detail_text: str) -> None:
        entry = self._guide_rows.get(key)
        if not entry:
            return
        entry["state"] = state
        entry["tag_lbl"].configure(text=tag_text)
        entry["detail_lbl"].configure(text=detail_text)
        self._paint_guide_rows()

    def _guide_make_shortcut(self) -> None:
        ok, msg = create_desktop_shortcut(BASE_DIR, "KurayamiRec")
        self._guide_shortcut_tone = "positive" if ok else "danger"
        self.lbl_guide_shortcut_status.configure(text=msg)
        self._set_label_fg(self.lbl_guide_shortcut_status, self._guide_shortcut_tone)
        self._log(msg)

    def _guide_launch_gdrive_setup(self) -> None:
        self._launch_gdrive_setup()
        self._set_guide_row_status(
            "rclone",
            "running",
            "Running",
            "Finish Google sign-in in the popup window, then click Refresh Checks",
        )

    def _guide_run_checks(self, cached_devices: Optional[List[AdbDevice]] = None) -> None:
        scrcpy_ok = bool(find_binary("scrcpy"))
        ffmpeg_ok = bool(find_binary("ffmpeg"))
        rclone_ok, rclone_msg = check_gdrive_status(self.var_gdrive_remote.get())
        if cached_devices is not None:
            devices = cached_devices
        else:
            devices, _ = list_adb_devices()
        ready_phones = [d for d in devices if d.state == "device"]

        if scrcpy_ok:
            self._set_guide_row_status("scrcpy", "ready", "Ready", "scrcpy and adb found")
        else:
            self._set_guide_row_status(
                "scrcpy",
                "missing",
                "Missing",
                "scrcpy.exe not found (extract scrcpy-win64 into ./scrcpy/)",
            )

        if ready_phones:
            self._set_guide_row_status(
                "phone",
                "ready",
                "Ready",
                f"Connected: {ready_phones[0].display_name}",
            )
        elif devices:
            self._set_guide_row_status(
                "phone",
                "action",
                "Action",
                "Phone detected — tap Allow USB debugging on your phone",
            )
        else:
            self._set_guide_row_status(
                "phone",
                "waiting",
                "Waiting",
                "No phone detected yet (plug in cable and click Refresh Checks)",
            )

        if ffmpeg_ok:
            self._set_guide_row_status(
                "ffmpeg",
                "ready",
                "Ready",
                "Waveforms, lossless trimming, highlights, and 1080p upscale ready",
            )
        else:
            self._set_guide_row_status(
                "ffmpeg",
                "optional",
                "Optional",
                "FFmpeg not found (MKV recordings work; needed for Lossless Trimmer)",
            )

        if rclone_ok:
            self._set_guide_row_status("rclone", "ready", "Ready", rclone_msg)
        else:
            self._set_guide_row_status("rclone", "optional", "Optional", rclone_msg)

    def _guide_continue(self) -> None:
        self.presets_data["show_startup_guide"] = bool(self.var_show_startup_guide.get())
        try:
            save_presets(self.presets_data)
        except Exception:
            pass
        self.refresh_devices()
        self._switch_view("recorder")

    def _open_startup_guide(self) -> None:
        self._switch_view("guide")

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
            if not self.temp_hud_wrap.winfo_ismapped():
                self.temp_hud_wrap.pack(side="right", padx=(0, 8), pady=7, after=self.conn_badge_wrap)
            self._fetch_phone_temp_once()
        else:
            self.temp_hud_wrap.pack_forget()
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

    def _paint_thermal_state(self) -> None:
        if not hasattr(self, "temp_hud_wrap"):
            return
        t = self.T
        tone_map = {
            "hot": "danger",
            "warm": "warning",
            "normal": "positive",
            "unknown": "text_muted",
        }
        fg_key = tone_map.get(self._thermal_level, "text_muted")
        border_key = fg_key if fg_key in ("danger", "warning") else "border_strong"
        self.temp_hud_wrap.configure(
            bg=t["raised"],
            highlightbackground=t[border_key],
            highlightcolor=t[border_key],
        )
        self.lbl_temp_hud.configure(bg=t["raised"], fg=t[fg_key])

        banner_border = "danger" if self._thermal_level == "hot" else "warning"
        self._set_card_border(self.thermal_banner, banner_border)
        self._set_label_fg(self.lbl_thermal_warn, banner_border)

    def _update_temp_hud_label(self, level: Optional[int], temp_c: Optional[float]) -> None:
        if not self.var_show_temp_hud.get():
            return
        if level is None and temp_c is None:
            self._thermal_level = "unknown"
            self.lbl_temp_hud.configure(text="Phone --% · --.-°C")
            self._paint_thermal_state()
            return
        lvl_str = f"{level}%" if level is not None else "--%"
        tmp_str = f"{temp_c:.1f}°C" if temp_c is not None else "--.-°C"
        if temp_c is not None and temp_c >= 41.0:
            self._thermal_level = "hot"
            self.lbl_temp_hud.configure(text=f"Hot {lvl_str} · {tmp_str}")
            self.lbl_thermal_warn.configure(
                text=f"Phone is hot ({tmp_str}) — consider switching to the 1280px Cool preset."
            )
            if not self.thermal_banner.winfo_ismapped():
                self.thermal_banner.pack(fill="x", pady=(0, 8), after=self.dev_card)
        elif temp_c is not None and temp_c >= 39.0:
            self._thermal_level = "warm"
            self.lbl_temp_hud.configure(text=f"Warm {lvl_str} · {tmp_str}")
            self.lbl_thermal_warn.configure(
                text=f"Phone warming up ({tmp_str}) — switch to 1280px Cool preset for long sessions."
            )
            if not self.thermal_banner.winfo_ismapped():
                self.thermal_banner.pack(fill="x", pady=(0, 8), after=self.dev_card)
        else:
            self._thermal_level = "normal"
            self.lbl_temp_hud.configure(text=f"Phone {lvl_str} · {tmp_str}")
            self.thermal_banner.pack_forget()
        self._paint_thermal_state()

    def _switch_to_cool_preset(self) -> None:
        if "landscape_cool_wireless" in self.presets_data.get("presets", {}):
            self.var_preset.set("landscape_cool_wireless")
            self._load_selected_preset()
            self._log("Switched to Cool / Wireless preset (1280px, 60fps, 8M CBR) to reduce phone heat.")
        else:
            self.var_max_size.set("1280")
            self.var_bitrate.set(8)
            self.var_bitrate_mode_label.set(BITRATE_MODE_LABELS[2])
        self.thermal_banner.pack_forget()

    def _toggle_advanced_panel(self) -> None:
        self._advanced_open = not self._advanced_open
        if self._advanced_open:
            self.adv_panel.grid(row=9, column=0, columnspan=4, sticky="ew", pady=(6, 0))
            self.btn_adv_toggle.configure(
                text="▾ Advanced (Router IP, HW encoder, bitrate mode & command preview)"
            )
        else:
            self.adv_panel.grid_forget()
            self.btn_adv_toggle.configure(
                text="▸ Advanced (Router IP, HW encoder, bitrate mode & command preview)"
            )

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
        self._set_btn_state(self.btn_detect_enc, "disabled", "Scanning...")
        self._log("Running scrcpy --list-encoders...")

        def _worker() -> None:
            encoders, err = list_scrcpy_encoders(serial=serial)
            self.after(0, self._on_detect_encoders_done, encoders, err)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_detect_encoders_done(self, encoders: List[EncoderInfo], err: Optional[str]) -> None:
        self._set_btn_state(self.btn_detect_enc, "normal", "Detect Encoders")
        if err and not encoders:
            self._log(f"Encoder scan failed: {err}")
            self._enc_hint_tone = "warning"
            self.lbl_enc_hint.configure(text="Scan failed (see Live log)")
            self._set_label_fg(self.lbl_enc_hint, self._enc_hint_tone)
            return
        self.encoders = encoders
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
            self._enc_hint_tone = "positive"
            self.lbl_enc_hint.configure(text=f"Locked HW encoder: {best_hw}")
            self._set_label_fg(self.lbl_enc_hint, self._enc_hint_tone)
            self._log(f"Detected {len(encoders)} encoders — locked hardware encoder: {best_hw}")
        else:
            self._enc_hint_tone = "warning"
            self.lbl_enc_hint.configure(text="No HW encoder found for selected codec")
            self._set_label_fg(self.lbl_enc_hint, self._enc_hint_tone)
            self._log(f"Detected {len(encoders)} encoders (no HW match for {self.var_vcodec.get()}).")

    # ---- Connection Badge & Wireless ADB ----

    def _paint_connection_badge(self) -> None:
        if not hasattr(self, "conn_badge_wrap"):
            return
        t = self.T
        if self._conn_badge_key in CONN_BADGE_MAP:
            text, fg_key = CONN_BADGE_MAP[self._conn_badge_key]
        else:
            text = self._conn_badge_text
            fg_key = "text_secondary"
        border_key = fg_key if fg_key in ("warning", "danger") else "border_strong"
        self.conn_badge_wrap.configure(
            bg=t["raised"],
            highlightbackground=t[border_key],
            highlightcolor=t[border_key],
        )
        self.lbl_device_badge.configure(text=text, bg=t["raised"], fg=t[fg_key])

    def _set_connection_badge(self, state: str) -> None:
        self._conn_badge_key = state
        if state not in CONN_BADGE_MAP:
            self._conn_badge_text = state
        self._paint_connection_badge()

    def _refresh_connect_menu_labels(self) -> None:
        saved_ip = self.var_saved_router_ip.get().strip()
        adv_lbl = (
            f"Advanced: set IP manually ({saved_ip})..."
            if saved_ip
            else "Advanced: set IP manually..."
        )
        self.connect_menu.entryconfigure(6, label=adv_lbl)

    def _prompt_router_ip(self) -> None:
        current = self.var_saved_router_ip.get().strip()
        val = simpledialog.askstring(
            "Saved 5 GHz Router IP",
            "Enter your phone IP on your home 5 GHz Wi-Fi (e.g. 192.168.1.5):",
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
            self._set_btn_state(self.btn_connect_menu, "disabled", label)
        else:
            self._set_btn_state(self.btn_connect_menu, "normal", "Wireless / Connect ▾")

    def _smart_auto_connect_clicked(self) -> None:
        router_ip = self.var_saved_router_ip.get().strip()
        usb_serial = self._find_usb_serial()
        self._set_connect_busy(True, "Connecting...")
        self._log("Auto connect wireless: finding your phone automatically...")

        def _worker() -> None:
            if usb_serial:
                ok_u, target_u, msg_u = switch_device_to_wifi(usb_serial)
                if ok_u and target_u:
                    self.after(0, self._on_wifi_switch_done, True, target_u, msg_u)
                    return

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
        self._set_connect_busy(True, "Connecting...")
        self._log(f"Connecting to saved 5 GHz Router IP: {router_ip}...")

        def _worker() -> None:
            ok, target, mode, msg = connect_single_wireless(router_ip, mode="router")
            self.after(0, self._on_dual_wireless_done, ok, target, mode, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _connect_hotspot_only_clicked(self) -> None:
        self._set_connect_busy(True, "Detecting...")
        self._log("Detecting phone 5 GHz hotspot default gateway via ipconfig...")

        def _worker() -> None:
            gw = detect_hotspot_gateway_ip()
            if not gw:
                self.after(
                    0,
                    self._on_dual_wireless_done,
                    False,
                    None,
                    "",
                    "No default gateway IPv4 found via ipconfig.",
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
            self.var_status.set("Wireless connect failed (see Live log)")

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

    def _paint_queue_button(self) -> None:
        if not hasattr(self, "btn_upload_all"):
            return
        if self._queued_count > 0:
            self.btn_upload_all.configure(text=f"Flush Queue ({self._queued_count})")
            self._set_btn_variant(self.btn_upload_all, "warning_queue")
        else:
            self.btn_upload_all.configure(text="Upload / Flush Queue")
            self._set_btn_variant(self.btn_upload_all, "secondary")

    def _update_queue_button_label(self) -> None:
        folder = Path(self.var_out_dir.get().strip() or str(BASE_DIR / "recordings"))
        queued = load_gdrive_queue(folder / GDRIVE_QUEUE_FILENAME)
        self._queued_count = len(queued)
        self._paint_queue_button()

    def _upload_existing_clips(self) -> None:
        folder = Path(self.var_out_dir.get().strip() or str(BASE_DIR / "recordings"))
        remote = self.var_gdrive_remote.get().strip() or "gdrive:KurayamiRec"
        queue_path = folder / GDRIVE_QUEUE_FILENAME
        self._set_btn_state(self.btn_upload_all, "disabled", "Uploading...")
        self._log(f"Flushing Google Drive queue and pending clips from {folder} to {remote}...")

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
        self._set_btn_state(self.btn_upload_all, "normal")
        self._update_queue_button_label()
        self._log(msg)
        if ok:
            self.var_status.set("Uploaded clips to Google Drive")
            messagebox.showinfo("Uploaded to Google Drive", msg)
        else:
            self.var_status.set("GDrive sync deferred (clips kept locally)")
            messagebox.showwarning("Google Drive Upload", msg)

    def _open_gdrive_folder(self) -> None:
        remote = self.var_gdrive_remote.get().strip() or "gdrive:KurayamiRec"
        self._log(f"Fetching Google Drive link for {remote}...")

        def _worker() -> None:
            ok, url_or_msg = get_gdrive_folder_url(remote, ensure_exists=True)
            self.after(0, self._on_open_gdrive_done, ok, url_or_msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_open_gdrive_done(self, ok: bool, url_or_msg: str) -> None:
        if ok and url_or_msg.startswith("http"):
            self._log(f"Google Drive folder link: {url_or_msg}")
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
            self._log("Optimization mode set to low-lag gaming: priority=0, H.264 16M 60fps, laptop audio offload.")
        elif mode == "ultra_light_upscale":
            self.var_vcodec.set("h264")
            self.var_max_size.set("1600")
            self.var_bitrate.set(16)
            self.var_fps.set("60")
            self.var_iframe.set("0")
            self.var_audio_dup.set(False)
            self.var_headless.set(True)
            self._log("Optimization mode set to ultra-light 3D: 1600px capture with auto-upscale to 1080p MP4.")

    def _refresh_preset_dropdown(self) -> None:
        presets = self.presets_data.get("presets", {})
        self._preset_label_to_key = {}
        labels: List[str] = []
        current_key = self.var_preset.get()
        current_label = ""
        for key, p in presets.items():
            lbl = str(p.get("label") or key).strip()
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
        res_txt = (
            "Native res"
            if ms == 0
            else (f"720p ({ms}px)" if ms == 1280 else f"1080p ({ms}px)" if ms == 1920 else f"{ms}px")
        )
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
        self.var_gdrive_remote.set(p.get("gdrive_remote", "gdrive:KurayamiRec"))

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
            gdrive_remote=self.var_gdrive_remote.get().strip() or "gdrive:KurayamiRec",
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
                text += "  | ffmpeg 720p to 1080p (lanczos+unsharp)"
            elif cfg.optimization_mode == "ultra_light_upscale":
                text += "  | ffmpeg 1080p upscale"
            if cfg.gdrive_auto_move:
                text += f"  | rclone move (queue on offline) to {cfg.gdrive_remote}"
        except Exception as exc:
            text = f"[Invalid setting: {exc}]"
        self.txt_cmd.configure(state="normal")
        self.txt_cmd.delete("1.0", "end")
        self.txt_cmd.insert("1.0", text)
        self.txt_cmd.configure(state="disabled")

    def _update_idle_status_guide(self, err: Optional[str]) -> None:
        if self.session and self.session.is_running:
            return
        self._status_active_tone = "text_secondary"
        if hasattr(self, "lbl_status"):
            self._set_label_fg(self.lbl_status, self._status_active_tone)
        if err:
            self.var_status.set("scrcpy/adb missing — open Setup Guide")
            return
        if not self.devices:
            self.var_status.set("Plug in phone or click Wireless / Connect")
            return
        ready = [d for d in self.devices if d.state == "device"]
        if not ready:
            self.var_status.set("Tap Allow on your phone screen")
            return
        self.var_status.set("Ready — F9 or Start Recording")

    def refresh_devices(self, prefer_serial: str = "") -> None:
        devices, err = list_adb_devices()
        self.devices = devices
        self._update_queue_button_label()
        if err:
            self._set_connection_badge("missing")
            self.cmb_device["values"] = []
            self.var_device.set("")
            self._update_idle_status_guide(err)
            self._log(err)
            return

        if not devices:
            self._set_connection_badge("none")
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
            self._set_connection_badge("auth")
        self._update_idle_status_guide(None)

    def _save_current_preset(self) -> None:
        name = simpledialog.askstring(
            "Save Preset",
            "Enter preset name (e.g. Gaming Cool):",
            initialvalue=self.var_preset_label.get() or self.var_preset.get(),
            parent=self,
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
            self._set_btn_state(self.btn_record, "disabled", "Stopping...")
            self._set_btn_state(self.btn_highlight, "disabled")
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
            messagebox.showwarning(
                "Select Mic",
                "Click Scan Mics and select a laptop microphone first (or uncheck Laptop mic).",
            )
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
        self._is_recording_ui = True
        self._status_active_tone = "text_primary"
        self._set_label_fg(self.lbl_status, self._status_active_tone)
        self._set_btn_variant(self.btn_record, "stop_rec")
        self._set_btn_state(self.btn_record, "normal", "Stop Recording (F9)")
        self._set_btn_state(self.btn_highlight, "normal")
        self._tick_timer()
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
                self.var_status.set(f"Reconnecting (part {self.session.part_number} saved) · {mb:.1f} MB")
            elif self.session.part_number > 1:
                self.var_status.set(f"Rec (part {self.session.part_number}) · {mm:02d}:{ss:02d} · {mb:.1f} MB")
            else:
                self.var_status.set(f"Rec · {mm:02d}:{ss:02d} · {mb:.1f} MB")
            self.after(500, self._tick_timer)

    def _on_recording_finished(
        self, rc: int, raw_path: Path, mp4_path: Optional[Path], moved_to_cloud: bool
    ) -> None:
        self._is_recording_ui = False
        self._status_active_tone = "text_secondary"
        self._set_label_fg(self.lbl_status, self._status_active_tone)
        self._set_btn_variant(self.btn_record, "primary")
        self._set_btn_state(self.btn_record, "normal", "Start Recording (F9)")
        self._set_btn_state(self.btn_highlight, "disabled")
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
            self.var_status.set(f"Queued for Drive: {final_file.name}")
            return
        if self.session and self.session.config.replay_buffer_only:
            cnt = len(self.session.saved_highlights)
            self.var_status.set(f"Replay buffer stopped — {cnt} highlight(s)")
            return
        final_file = mp4_path or raw_path
        if final_file.is_file() and final_file.stat().st_size > 0:
            self.last_recorded_file = final_file
            mb = final_file.stat().st_size / (1024 * 1024)
            tag = "Dropped — saved" if (self.session and self.session.connection_state == "dropped") else "Saved"
            audio_tag = ""
            if self.session and self.session.config.record_audio:
                if self.session.last_has_audio is True:
                    audio_tag = " · Audio OK"
                elif self.session.last_has_audio is False:
                    audio_tag = " · No audio"
            self.var_status.set(f"{tag}: {final_file.name} ({mb:.1f} MB){audio_tag}")
        else:
            self.var_status.set(f"Stopped (code {rc}) — check log")

    # ---- Lossless Trimmer Logic ----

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
        self._ed_preview_photo = None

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
        w = max(440, self.ed_timeline.winfo_width() if self.ed_timeline.winfo_width() > 20 else 480)
        wave_color = self.T["waveform"]

        def _worker() -> None:
            png, _ = extract_waveform_png(
                path, width=w, height=46, out_png=self._ed_wave_png, color=wave_color
            )
            self.after(0, self._ed_apply_waveform, png)

        threading.Thread(target=_worker, daemon=True).start()

    def _ed_apply_waveform(self, png_path: Optional[Path]) -> None:
        if png_path and png_path.is_file():
            try:
                self._ed_wave_photo = tk.PhotoImage(file=str(png_path))
                self._ed_draw_timeline()
            except Exception:
                pass

    def _ed_on_tracks_resize(self, event: tk.Event) -> None:
        wrap = max(180, event.width - 28)
        for lbl in getattr(self, "_ed_track_detail_labels", []):
            try:
                lbl.configure(wraplength=wrap)
            except Exception:
                pass

    def _ed_rebuild_tracks_ui(self) -> None:
        for child in self.tracks_frame.winfo_children():
            child.destroy()
        self.ed_stream_vars.clear()
        self._ed_track_detail_labels: List[ttk.Label] = []
        if not self.ed_streams:
            ttk.Label(self.tracks_frame, text="No stream details found.", style="Muted.TLabel").pack(anchor="w")
            return
        cur_w = max(220, self.tracks_frame.winfo_width() - 28)
        for st in self.ed_streams:
            var = tk.BooleanVar(value=True)
            self.ed_stream_vars.append((st.map_spec, var))
            ttk.Checkbutton(
                self.tracks_frame,
                text=f"[{st.map_spec}] {st.stream_type} ({st.codec})",
                variable=var,
            ).pack(anchor="w", pady=(2, 0))
            if st.summary:
                detail = ttk.Label(
                    self.tracks_frame,
                    text=st.summary,
                    style="MutedMono.TLabel",
                    wraplength=cur_w,
                    justify="left",
                )
                detail.pack(anchor="w", padx=(20, 0), pady=(0, 3))
                self._ed_track_detail_labels.append(detail)

    def _ed_refresh_segments_ui(self) -> None:
        self.lst_segments.delete(0, "end")
        for idx, (s, e) in enumerate(self.ed_segments, start=1):
            dur = max(0.0, e - s)
            marker = ">" if (idx - 1) == self.ed_active_seg_idx else " "
            self.lst_segments.insert(
                "end",
                f"{marker} {idx:02d}  {format_timestamp(s)} - {format_timestamp(e)} ({dur:.1f}s)",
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
        if not hasattr(self, "lbl_mode_badge"):
            return
        if self._ed_is_lossless():
            self._ed_mode_is_concat = False
            self.var_ed_mode_badge.set("Lossless instant copy · 0% quality loss")
            self._set_label_fg(self.lbl_mode_badge, "positive")
        else:
            self._ed_mode_is_concat = True
            self.var_ed_mode_badge.set("Multi-clip concat")
            self._set_label_fg(self.lbl_mode_badge, "text_primary")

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
        t = self.T
        c = self.ed_timeline
        c.delete("all")
        w = max(10, c.winfo_width() if c.winfo_width() > 20 else 480)
        h = max(10, c.winfo_height() if c.winfo_height() > 20 else 48)
        c.create_rectangle(0, 0, w, h, fill=t["recessed"], outline="")

        # Pass 1: subtle neutral segment veil behind waveform
        if self.ed_duration > 0:
            for idx, (s, e) in enumerate(self.ed_segments):
                x1 = int((s / self.ed_duration) * w)
                x2 = max(x1 + 3, int((e / self.ed_duration) * w))
                is_active = idx == self.ed_active_seg_idx
                c.create_rectangle(
                    x1,
                    3,
                    x2,
                    h - 3,
                    fill=t["seg_active_fill"] if is_active else t["seg_inactive_fill"],
                    stipple="gray25",
                    outline="",
                )

        # Pass 2: crisp monochrome waveform bars above segment veil
        if self._ed_wave_photo is not None:
            c.create_image(w // 2, h // 2, image=self._ed_wave_photo, anchor="center")

        if self.ed_duration <= 0:
            return

        # Pass 3: crisp segment outline borders and tag pills
        for idx, (s, e) in enumerate(self.ed_segments):
            x1 = int((s / self.ed_duration) * w)
            x2 = max(x1 + 3, int((e / self.ed_duration) * w))
            is_active = idx == self.ed_active_seg_idx
            if is_active:
                c.create_rectangle(
                    x1,
                    3,
                    x2,
                    h - 3,
                    fill="",
                    outline=t["seg_active_border"],
                    width=2,
                )
                if x2 - x1 > 28:
                    tag = f"#{idx + 1}"
                    tw = max(22, len(tag) * 7 + 8)
                    c.create_rectangle(x1 + 5, 6, x1 + 5 + tw, 20, fill=t["seg_tag_bg"], outline="")
                    c.create_text(
                        x1 + 5 + tw // 2, 13, text=tag, fill=t["seg_tag_fg"], font=self._font(8, "mono")
                    )
            else:
                c.create_rectangle(
                    x1,
                    3,
                    x2,
                    h - 3,
                    fill="",
                    outline=t["seg_inactive_border"],
                    width=1,
                )
                if x2 - x1 > 28:
                    tag = f"#{idx + 1}"
                    tw = max(22, len(tag) * 7 + 8)
                    c.create_rectangle(
                        x1 + 5,
                        6,
                        x1 + 5 + tw,
                        20,
                        fill=t["seg_inactive_tag_bg"],
                        outline=t["seg_inactive_border"],
                        width=1,
                    )
                    c.create_text(
                        x1 + 5 + tw // 2, 13, text=tag, fill=t["seg_inactive_tag_fg"], font=self._font(8, "mono")
                    )

        # Pass 4: razor-sharp playhead on top
        px = int((self.ed_playhead / self.ed_duration) * w)
        c.create_line(px, 0, px, h, fill=t["playhead"], width=2)

    def _ed_update_timecode(self) -> None:
        if self.ed_duration <= 0:
            self.var_ed_timecode.set("00:00:00.00 / 00:00:00.00 · 0 seg · I start · O end · S split")
            return
        total_keep = sum(max(0.0, e - s) for s, e in self.ed_segments)
        self.var_ed_timecode.set(
            f"{format_timestamp(self.ed_playhead)} / {format_timestamp(self.ed_duration)} · "
            f"{len(self.ed_segments)} seg ({total_keep:.1f}s) · I start · O end · S split"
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
                max_width=480,
                max_height=270,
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
            cw = max(10, self.ed_canvas.winfo_width() if self.ed_canvas.winfo_width() > 20 else 480)
            ch = max(10, self.ed_canvas.winfo_height() if self.ed_canvas.winfo_height() > 20 else 270)
            self.ed_canvas.create_image(cw // 2, ch // 2, image=photo, anchor="center")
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
        self._ed_log(f"Live preview: {' '.join(cmd)}")
        creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        subprocess.Popen(cmd, creationflags=creationflags)

    def _ed_refresh_clip_listbox(self) -> None:
        self.lst_clips.delete(0, "end")
        main_str = self.var_ed_input.get().strip()
        if main_str:
            self.lst_clips.insert("end", f"01  {Path(main_str).name} (active cuts)")
        for idx, clip in enumerate(self.ed_extra_clips, start=2):
            self.lst_clips.insert("end", f"{idx:02d}  {clip.name}")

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

        self._set_btn_state(self.btn_ed_export, "disabled", "Exporting...")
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
        self._set_btn_state(self.btn_ed_export, "normal", "Export Lossless")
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
        remote = self.var_gdrive_remote.get().strip() or "gdrive:KurayamiRec"
        self._set_btn_state(self.btn_ed_gdrive, "disabled", "Uploading...")
        self._ed_log(f"Uploading {target.name} to {remote}...")

        def _worker() -> None:
            ok, msg = move_to_gdrive(target, remote)
            self.after(0, self._on_ed_gdrive_done, ok, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_ed_gdrive_done(self, ok: bool, msg: str) -> None:
        self._set_btn_state(self.btn_ed_gdrive, "normal", "Upload GDrive")
        self._ed_log(msg)
        self.var_ed_status.set(msg)
        if ok:
            messagebox.showinfo("Uploaded to Google Drive", msg)
        else:
            messagebox.showwarning("Upload Failed", msg)

    def _load_app_icons(self) -> None:
        if os.name == "nt":
            ico = find_asset("assets/kurayamirec.ico")
            if ico is not None:
                try:
                    self.iconbitmap(default=str(ico))
                except Exception:
                    pass
        png = find_asset("assets/kurayamirec.png")
        if png is not None:
            try:
                self._app_icon_photo = tk.PhotoImage(file=str(png))
                self.iconphoto(True, self._app_icon_photo)
            except Exception:
                pass
        brand_png = find_asset("assets/kurayamirec_24.png")
        if brand_png is not None:
            try:
                self._brand_icon_photo = tk.PhotoImage(file=str(brand_png))
            except Exception:
                pass

    def _on_close(self) -> None:
        self.hotkey_listener.stop()
        if self._hud_poll_job:
            self.after_cancel(self._hud_poll_job)
        if self.session and self.session.is_running:
            self.session.stop()
        self.destroy()


if __name__ == "__main__":
    app = KurayamiRecApp()
    app.mainloop()
