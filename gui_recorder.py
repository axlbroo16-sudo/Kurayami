"""Kurayami v3.3 — Monochrome Studio Console (CustomTkinter).

Complete studio redesign built with CustomTkinter (TomSchimansky/CustomTkinter) and layout
patterns inspired by escrcpy and LosslessCut:
- Left Studio Sidebar: Icon 10 brand mark, Recorder / Lossless Trimmer / Setup Guide nav,
  Device Hardware Card (live status dot, selector, telemetry, wireless ADB menu), and
  Dark / Light monochrome switch.
- Strict B&W chrome: every button, segmented selector, preset pill, dropdown, and input is
  black & white; semantic color is reserved strictly for ON/OFF toggle switches (green ON,
  muted OFF) and live status dots / telemetry / recording tally / timeline playhead.
- Recorder: 1-click preset grid, 2-column grouped cards (Video & capture, Capture behavior,
  Audio & microphone, Storage & cloud), collapsible Advanced & Live Log drawers, and pinned
  bottom Transport Dock with F9/F10 hotkeys.
- Lossless Trimmer: Waveform timeline with vermilion playhead, I / O / S keyboard cuts,
  live preview frame, stream toggles, multi-clip concat, snapshots, and lossless copy export.
- Setup Guide: Live system check rows, storage & Desktop shortcut card, 2x2 quick guide.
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
from tkinter import filedialog, messagebox, simpledialog
from typing import Any, Callable, Dict, List, Optional, Tuple

import customtkinter as ctk

try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore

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

# Color tokens: (light, dark) pairs for CustomTkinter + per-mode dicts for raw tk widgets.
C: Dict[str, Tuple[str, str]] = {
    "sidebar": ("#f2f2f4", "#0a0a0c"),
    "app": ("#f8f8fa", "#101013"),
    "card": ("#ffffff", "#16161a"),
    "raised": ("#f4f4f5", "#1e1e23"),
    "hover": ("#e8e8ec", "#28282f"),
    "recessed": ("#f1f1f4", "#0c0c0f"),
    "border": ("#e4e4e7", "#242429"),
    "border_strong": ("#d4d4d8", "#32323a"),
    "text_primary": ("#09090b", "#f4f4f5"),
    "text_secondary": ("#52525b", "#a1a1aa"),
    "text_muted": ("#71717a", "#787882"),
    "btn_primary_bg": ("#09090b", "#f4f4f5"),
    "btn_primary_hover": ("#27272a", "#dcdce0"),
    "btn_primary_fg": ("#ffffff", "#09090b"),
    "btn_sec_bg": ("#ffffff", "#1e1e23"),
    "btn_sec_hover": ("#f0f0f3", "#292930"),
    "btn_sec_fg": ("#09090b", "#f4f4f5"),
    "btn_sec_border": ("#d4d4d8", "#32323a"),
    "btn_ghost_hover": ("#e8e8ec", "#1e1e23"),
    "btn_disabled_bg": ("#f0f0f3", "#18181c"),
    "btn_disabled_fg": ("#a1a1aa", "#52525b"),
    "switch_on": ("#1f9d60", "#2ecc71"),
    "switch_off": ("#d4d4d8", "#2d2d34"),
    "switch_thumb": ("#ffffff", "#f4f4f5"),
    "positive": ("#168a4e", "#2ecc71"),
    "warning": ("#b47412", "#e5a93c"),
    "danger": ("#c9343a", "#e5484d"),
    "dot_idle": ("#a1a1aa", "#52525b"),
    "slider_track": ("#d4d4d8", "#2a2a31"),
    "waveform": ("#71717a", "#71717a"),
    "playhead": ("#c9343a", "#e5484d"),
    "seg_active_fill": ("#e4e4e7", "#27272e"),
    "seg_active_border": ("#09090b", "#f4f4f5"),
    "seg_inactive_fill": ("#f4f4f5", "#18181d"),
    "seg_inactive_border": ("#a1a1aa", "#3f3f46"),
    "seg_tag_bg": ("#09090b", "#f4f4f5"),
    "seg_tag_fg": ("#ffffff", "#09090b"),
    "seg_inact_tag_bg": ("#e4e4e7", "#222228"),
    "seg_inact_tag_fg": ("#52525b", "#a1a1aa"),
    "listbox_sel_bg": ("#09090b", "#f4f4f5"),
    "listbox_sel_fg": ("#ffffff", "#09090b"),
}

OPT_LABELS = {
    "off": "Off (manual settings)",
    "low_lag_gaming": "Low-lag gaming (zero touch delay)",
    "ultra_light_upscale": "Ultra-light 3D (1600px -> 1080p)",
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

SIZE_UI_TO_VAL = {"Native": "0", "1920": "1920", "1600": "1600", "1280": "1280", "720": "720"}
SIZE_VAL_TO_UI = {v: k for k, v in SIZE_UI_TO_VAL.items()}
VCODEC_UI_TO_VAL = {"H.264": "h264", "H.265": "h265", "AV1": "av1"}
VCODEC_VAL_TO_UI = {v: k for k, v in VCODEC_UI_TO_VAL.items()}
ORIENT_UI_TO_VAL = {"@270": "@270", "@90": "@90", "@0": "@0", "Auto": "auto"}
ORIENT_VAL_TO_UI = {v: k for k, v in ORIENT_UI_TO_VAL.items()}
CONTAINER_UI_TO_VAL = {"MKV": "mkv", "MP4": "mp4"}
CONTAINER_VAL_TO_UI = {v: k for k, v in CONTAINER_UI_TO_VAL.items()}
ACODEC_UI_TO_VAL = {"Auto": "auto", "Opus": "opus", "AAC": "aac", "FLAC": "flac"}
ACODEC_VAL_TO_UI = {v: k for k, v in ACODEC_UI_TO_VAL.items()}
MIC_TRACK_UI_TO_KEY = {"Mix 1 track": "mix", "Separate 2 tracks": "separate_tracks"}
MIC_TRACK_KEY_TO_UI = {v: k for k, v in MIC_TRACK_UI_TO_KEY.items()}

CONN_BADGE_MAP: Dict[str, Tuple[str, str]] = {
    "usb": ("USB Connected", "positive"),
    "router": ("Wi-Fi Router", "positive"),
    "hotspot": ("5 GHz Hotspot", "positive"),
    "reconnecting": ("Reconnecting", "warning"),
    "dropped": ("Dropped", "danger"),
    "none": ("No phone", "warning"),
    "auth": ("Allow USB", "warning"),
    "missing": ("scrcpy missing", "danger"),
    "checking": ("Checking USB", "dot_idle"),
}

GUIDE_TAG_TONES: Dict[str, str] = {
    "ready": "positive",
    "missing": "danger",
    "action": "warning",
    "waiting": "warning",
    "running": "warning",
    "optional": "dot_idle",
}

PRESET_SHORT_META: Dict[str, Tuple[str, str]] = {
    "landscape_hq_usb": ("High Quality", "1080p · 60fps · 16M VBR"),
    "landscape_cool_wireless": ("Cool / Wireless", "720p · 60fps · 8M CBR"),
    "landscape_low_lag": ("Low-Lag Gaming", "Native · 60fps · Prio 0"),
    "landscape_ultra_light_upscale": ("Ultra-Light 3D", "1600px -> 1080p"),
    "landscape_gdrive_zero_disk": ("Cloud Zero-Disk", "Native -> GDrive"),
    "landscape_max_h264": ("Max Quality H.264", "Native · 60fps · 24M"),
}


class BWSegmentedButton(ctk.CTkSegmentedButton):
    """Monochrome B&W segmented control with inverted selected text for high contrast."""

    def __init__(
        self,
        master: Any,
        selected_text_color: Tuple[str, str] = C["btn_primary_fg"],
        unselected_text_color: Tuple[str, str] = C["text_secondary"],
        **kwargs,
    ) -> None:
        self._bw_sel_text = selected_text_color
        self._bw_unsel_text = unselected_text_color
        kwargs.setdefault("fg_color", C["recessed"])
        kwargs.setdefault("selected_color", C["btn_primary_bg"])
        kwargs.setdefault("selected_hover_color", C["btn_primary_hover"])
        kwargs.setdefault("unselected_color", C["recessed"])
        kwargs.setdefault("unselected_hover_color", C["hover"])
        kwargs.setdefault("text_color", unselected_text_color)
        kwargs.setdefault("text_color_disabled", C["btn_disabled_fg"])
        kwargs.setdefault("corner_radius", 8)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("height", 30)
        super().__init__(master, **kwargs)
        self._sync_bw_text_colors()

    def _sync_bw_text_colors(self) -> None:
        cur = self.get()
        for val, btn in self._buttons_dict.items():
            btn.configure(
                text_color=self._bw_sel_text if val == cur else self._bw_unsel_text,
                border_width=0,
            )

    def _select_button_by_value(self, value: str) -> None:
        super()._select_button_by_value(value)
        if value in self._buttons_dict:
            self._buttons_dict[value].configure(text_color=self._bw_sel_text)

    def _unselect_button_by_value(self, value: str) -> None:
        super()._unselect_button_by_value(value)
        if value in self._buttons_dict:
            self._buttons_dict[value].configure(text_color=self._bw_unsel_text)

    def set(self, value: str, from_variable_callback: bool = False, from_button_callback: bool = False) -> None:
        super().set(value, from_variable_callback=from_variable_callback, from_button_callback=from_button_callback)
        self._sync_bw_text_colors()

    def configure(self, **kwargs) -> None:
        super().configure(**kwargs)
        self._sync_bw_text_colors()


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
        if os.name == "nt" and self._thread_id is not None:
            try:
                ctypes.windll.user32.PostThreadMessageW(self._thread_id, self.WM_QUIT, 0, 0)
            except Exception:
                pass
        self._thread = None
        self._thread_id = None

    def _loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = kernel32.GetCurrentThreadId()
        user32.RegisterHotKey(None, self.HOTKEY_F9, 0x4000, self.VK_F9)
        user32.RegisterHotKey(None, self.HOTKEY_F10, 0x4000, self.VK_F10)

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

        msg = MSG()
        try:
            while self._running:
                ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if ret <= 0:
                    break
                if msg.message == self.WM_HOTKEY:
                    if msg.wParam == self.HOTKEY_F9:
                        self.on_f9()
                    elif msg.wParam == self.HOTKEY_F10:
                        self.on_f10()
        finally:
            user32.UnregisterHotKey(None, self.HOTKEY_F9)
            user32.UnregisterHotKey(None, self.HOTKEY_F10)
            self._running = False


class KurayamiApp(ctk.CTk):
    def __init__(self) -> None:
        self.presets_data: Dict = load_presets()
        saved_theme = str(self.presets_data.get("ui_theme", "dark")).strip().lower()
        self.theme_name: str = saved_theme if saved_theme in ("dark", "light") else "dark"

        if os.name == "nt":
            try:
                ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                    "Kurayami.StudioConsole.3"
                )
            except Exception:
                pass

        ctk.set_appearance_mode(self.theme_name)
        ctk.set_default_color_theme("dark-blue")
        super().__init__(fg_color=C["app"])

        self.title("Kurayami v3.3 — Studio Console")
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        init_w = min(1160, max(960, screen_w - 48))
        init_h = min(660, max(580, screen_h - 60))
        pos_x = max(0, (screen_w - init_w) // 2)
        pos_y = max(0, (screen_h - init_h - 36) // 2)
        self.geometry(f"{init_w}x{init_h}+{pos_x}+{pos_y}")
        self.minsize(940, 560)

        self._app_icon_photo: Optional[tk.PhotoImage] = None
        self._brand_ctk_img: Optional[ctk.CTkImage] = None
        self._load_app_icons()

        self.devices: List[AdbDevice] = []
        self.encoders: List[EncoderInfo] = []
        self.connection_mode: str = "usb"
        self.session: Optional[RecordingSession] = None
        self.last_recorded_file: Optional[Path] = None
        self.last_edited_file: Optional[Path] = None
        self._hud_poll_job: Optional[str] = None
        self._advanced_open: bool = False
        self._log_open: bool = False
        self._log_unread: int = 0
        self._is_recording_ui: bool = False
        self.active_view: str = "recorder"
        self.active_ed_subtab: str = "cuts"
        self._conn_badge_key: str = "checking"
        self._conn_badge_text: str = "Checking USB"
        self._thermal_level: str = "unknown"
        self._queued_count: int = 0
        self._preset_buttons: Dict[str, ctk.CTkButton] = {}
        self._preset_label_to_key: Dict[str, str] = {}
        self._nav_buttons: Dict[str, ctk.CTkButton] = {}
        self._guide_rows: Dict[str, Dict[str, Any]] = {}
        self._ed_track_widgets: List[ctk.CTkSwitch] = []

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
        self._ed_preview_png = Path(tempfile.gettempdir()) / "kurayami_live_preview.png"
        self._ed_wave_png = Path(tempfile.gettempdir()) / "kurayami_waveform.png"

        self.hotkey_listener = WindowsHotkeyListener(
            on_f9=lambda: self.after(0, self._hotkey_f9_triggered),
            on_f10=lambda: self.after(0, self._hotkey_f10_triggered),
        )

        self._init_fonts()
        self._init_vars()
        self._build_ui()
        self._bind_editor_keys()
        self._load_selected_preset()
        self.refresh_devices()
        self._update_command_preview()
        self._sync_hotkeys()
        self._sync_temp_hud()
        self._paint_raw_tk_theme()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        if self.presets_data.get("show_startup_guide", True) and (
            not find_binary("scrcpy") or not any(d.state == "device" for d in self.devices)
        ):
            self._switch_view("guide", cached_devices=self.devices)
        else:
            self._switch_view("recorder")

        # Re-apply Kurayami icon after CustomTkinter's internal 200ms icon callback
        self.after(250, self._load_app_icons)
        self.after(260, self._sync_windows_titlebar)

    def _safe_after(self, delay_ms: int, fn: Callable, *args: Any) -> None:
        try:
            self.after(delay_ms, fn, *args)
        except (RuntimeError, tk.TclError):
            pass

    def _c(self, key: str) -> str:
        """Resolve color tuple for current mode (used only by raw tk widgets & canvas)."""
        pair = C[key]
        return pair[1] if self.theme_name == "dark" else pair[0]

    # ---- Typography & Window Chrome ----

    def _init_fonts(self) -> None:
        try:
            installed = {f.lower() for f in tkfont.families(self)}
        except Exception:
            installed = set()
        self._font_ui = "Segoe UI"
        self._has_segoe_semi = "segoe ui semibold" in installed
        self._font_semi = "Segoe UI Semibold" if self._has_segoe_semi else "Segoe UI"
        self._font_mono = "Cascadia Mono" if "cascadia mono" in installed else "Consolas"

    def _ctk_font(self, size: int = 12, role: str = "regular") -> ctk.CTkFont:
        if role == "semibold":
            if self._has_segoe_semi:
                return ctk.CTkFont(family=self._font_semi, size=size)
            return ctk.CTkFont(family=self._font_ui, size=size, weight="bold")
        if role == "mono":
            return ctk.CTkFont(family=self._font_mono, size=size)
        return ctk.CTkFont(family=self._font_ui, size=size)

    def _tk_font(self, size: int = 9, role: str = "regular") -> Tuple:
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
                    res = dwm(ctypes.c_void_p(hwnd), ctypes.c_uint(attr), ctypes.byref(dark), ctypes.sizeof(dark))
                    if res == 0:
                        break
                except Exception:
                    continue
            ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(hwnd), 0, 0, 0, 0, 0, 0x0027)
        except Exception:
            pass

    def _load_app_icons(self) -> None:
        if os.name == "nt":
            ico = find_asset("assets/kurayami.ico")
            if ico is not None:
                try:
                    self.wm_iconbitmap(str(ico))
                except Exception:
                    pass
        png = find_asset("assets/kurayami.png")
        if png is not None:
            try:
                if self._app_icon_photo is None:
                    self._app_icon_photo = tk.PhotoImage(file=str(png))
                self.iconphoto(True, self._app_icon_photo)
            except Exception:
                pass
            if Image is not None and self._brand_ctk_img is None:
                try:
                    pil_img = Image.open(png).convert("RGBA")
                    self._brand_ctk_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(26, 26))
                except Exception:
                    pass

    # ---- B&W Control Factories ----

    def _bw_primary_btn(self, parent: Any, text: str, command: Callable, height: int = 34, **kw) -> ctk.CTkButton:
        kw.setdefault("font", self._ctk_font(12, "semibold"))
        kw.setdefault("corner_radius", 8)
        kw.setdefault("border_width", 0)
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            height=height,
            fg_color=C["btn_primary_bg"],
            hover_color=C["btn_primary_hover"],
            text_color=C["btn_primary_fg"],
            text_color_disabled=C["btn_disabled_fg"],
            **kw,
        )

    def _bw_sec_btn(self, parent: Any, text: str, command: Callable, height: int = 30, **kw) -> ctk.CTkButton:
        kw.setdefault("font", self._ctk_font(12))
        kw.setdefault("corner_radius", 8)
        kw.setdefault("border_width", 1)
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            height=height,
            fg_color=C["btn_sec_bg"],
            hover_color=C["btn_sec_hover"],
            border_color=C["btn_sec_border"],
            text_color=C["btn_sec_fg"],
            text_color_disabled=C["btn_disabled_fg"],
            **kw,
        )

    def _bw_ghost_btn(self, parent: Any, text: str, command: Callable, height: int = 28, **kw) -> ctk.CTkButton:
        kw.setdefault("font", self._ctk_font(12))
        kw.setdefault("corner_radius", 8)
        kw.setdefault("border_width", 0)
        return ctk.CTkButton(
            parent,
            text=text,
            command=command,
            height=height,
            fg_color="transparent",
            hover_color=C["btn_ghost_hover"],
            text_color=C["text_secondary"],
            text_color_disabled=C["btn_disabled_fg"],
            **kw,
        )

    def _bw_option_menu(self, parent: Any, variable: tk.StringVar, values: List[str], height: int = 30, **kw) -> ctk.CTkOptionMenu:
        kw.setdefault("font", self._ctk_font(12))
        kw.setdefault("dropdown_font", self._ctk_font(12))
        kw.setdefault("corner_radius", 8)
        return ctk.CTkOptionMenu(
            parent,
            variable=variable,
            values=values,
            height=height,
            fg_color=C["raised"],
            button_color=C["raised"],
            button_hover_color=C["hover"],
            text_color=C["text_primary"],
            text_color_disabled=C["btn_disabled_fg"],
            dropdown_fg_color=C["raised"],
            dropdown_hover_color=C["hover"],
            dropdown_text_color=C["text_primary"],
            **kw,
        )

    def _bw_combobox(self, parent: Any, variable: tk.StringVar, values: List[str], height: int = 30, **kw) -> ctk.CTkComboBox:
        kw.setdefault("font", self._ctk_font(12))
        kw.setdefault("dropdown_font", self._ctk_font(12))
        kw.setdefault("corner_radius", 8)
        kw.setdefault("border_width", 1)
        return ctk.CTkComboBox(
            parent,
            variable=variable,
            values=values,
            height=height,
            fg_color=C["raised"],
            border_color=C["border_strong"],
            button_color=C["raised"],
            button_hover_color=C["hover"],
            text_color=C["text_primary"],
            dropdown_fg_color=C["raised"],
            dropdown_hover_color=C["hover"],
            dropdown_text_color=C["text_primary"],
            **kw,
        )

    def _bw_entry(self, parent: Any, variable: tk.StringVar, height: int = 30, **kw) -> ctk.CTkEntry:
        kw.setdefault("font", self._ctk_font(12))
        kw.setdefault("corner_radius", 8)
        kw.setdefault("border_width", 1)
        return ctk.CTkEntry(
            parent,
            textvariable=variable,
            height=height,
            fg_color=C["recessed"],
            border_color=C["border_strong"],
            text_color=C["text_primary"],
            placeholder_text_color=C["text_muted"],
            **kw,
        )

    def _color_switch(
        self,
        parent: Any,
        variable: tk.BooleanVar,
        command: Optional[Callable[[], None]] = None,
    ) -> ctk.CTkSwitch:
        return ctk.CTkSwitch(
            parent,
            text="",
            variable=variable,
            command=command,
            width=42,
            height=22,
            switch_width=40,
            switch_height=20,
            corner_radius=12,
            progress_color=C["switch_on"],
            fg_color=C["switch_off"],
            button_color=C["switch_thumb"],
            button_hover_color=C["switch_thumb"],
        )

    def _make_card(self, parent: Any, corner_radius: int = 14) -> ctk.CTkFrame:
        return ctk.CTkFrame(
            parent,
            fg_color=C["card"],
            border_color=C["border"],
            border_width=1,
            corner_radius=corner_radius,
        )

    def _make_divider(self, parent: Any, pady: Tuple[int, int] = (8, 8)) -> ctk.CTkFrame:
        div = ctk.CTkFrame(parent, height=1, fg_color=C["border"], corner_radius=0)
        div.pack(fill="x", pady=pady)
        return div

    def _switch_row(
        self,
        parent: Any,
        title: str,
        variable: tk.BooleanVar,
        subtitle: str = "",
        command: Optional[Callable[[], None]] = None,
        pady: Tuple[int, int] = (2, 2),
    ) -> ctk.CTkSwitch:
        row = ctk.CTkFrame(parent, fg_color="transparent")
        row.pack(fill="x", pady=pady)
        text_col = ctk.CTkFrame(row, fg_color="transparent")
        text_col.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ctk.CTkLabel(
            text_col,
            text=title,
            font=self._ctk_font(12),
            text_color=C["text_primary"],
            anchor="w",
        ).pack(side="left")
        if subtitle:
            ctk.CTkLabel(
                text_col,
                text=f"  {subtitle}",
                font=self._ctk_font(10),
                text_color=C["text_muted"],
                anchor="w",
            ).pack(side="left")
        sw = self._color_switch(row, variable=variable, command=command)
        sw.pack(side="right", anchor="center")
        return sw

    def _labeled_seg(
        self,
        parent: Any,
        label: str,
        values: List[str],
        initial: str,
        command: Callable[[str], None],
        pady: Tuple[int, int] = (0, 4),
    ) -> BWSegmentedButton:
        box = ctk.CTkFrame(parent, fg_color="transparent")
        box.pack(fill="x", pady=pady)
        ctk.CTkLabel(
            box,
            text=label,
            font=self._ctk_font(11),
            text_color=C["text_secondary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 2))
        seg = BWSegmentedButton(
            box,
            values=values,
            command=command,
            font=self._ctk_font(11, "semibold"),
            height=26,
        )
        seg.set(initial)
        seg.pack(fill="x")
        return seg

    # ---- Variables ----

    def _init_vars(self) -> None:
        self.var_device = tk.StringVar(value="")
        self.var_preset = tk.StringVar(value=self.presets_data.get("default_preset", "landscape_hq_usb"))
        self.var_preset_label = tk.StringVar(value="")
        self.var_preset_hint = tk.StringVar(value="")
        self.var_opt_label = tk.StringVar(value=OPT_LABELS["off"])
        self.var_max_size = tk.StringVar(value="1920")
        self.var_fps = tk.StringVar(value="60")
        self.var_bitrate = tk.IntVar(value=16)
        self.var_bitrate_display = tk.StringVar(value="16 Mbps")
        self.var_vcodec = tk.StringVar(value="h264")
        self.var_video_encoder = tk.StringVar(value=self.presets_data.get("preferred_hw_encoder", ""))
        self.var_bitrate_mode_label = tk.StringVar(value=BITRATE_MODE_LABELS[0])
        self.var_iframe = tk.StringVar(value="1")
        self.var_orient = tk.StringVar(value="@270")
        self.var_low_lag_record_only = tk.BooleanVar(value=False)
        self.var_upscale_720p = tk.BooleanVar(value=False)
        self.var_container = tk.StringVar(value="mkv")
        self.var_remux = tk.BooleanVar(value=True)
        self.var_auto_reconnect = tk.BooleanVar(value=True)
        self.var_saved_router_ip = tk.StringVar(value=self.presets_data.get("saved_router_ip", ""))
        self.var_audio = tk.BooleanVar(value=True)
        self.var_audio_dup = tk.BooleanVar(value=False)
        self.var_acodec = tk.StringVar(value="auto")
        self.var_abitrate = tk.StringVar(value="192")
        self.var_headless = tk.BooleanVar(value=True)
        self.var_screen_off = tk.BooleanVar(value=False)
        self.var_stay_awake = tk.BooleanVar(value=True)
        self.var_gdrive_move = tk.BooleanVar(value=False)
        self.var_gdrive_remote = tk.StringVar(value=self.presets_data.get("gdrive_remote", "gdrive:Kurayami"))
        default_out = str((BASE_DIR / self.presets_data.get("output_dir", "recordings")).resolve())
        self.var_out_dir = tk.StringVar(value=default_out)
        self.var_status = tk.StringVar(value="Ready · F9 to record")

        self.var_hotkeys_beep = tk.BooleanVar(value=bool(self.presets_data.get("enable_hotkeys_beep", True)))
        self.var_show_temp_hud = tk.BooleanVar(value=bool(self.presets_data.get("show_temp_hud_laptop", True)))
        self.var_show_startup_guide = tk.BooleanVar(value=bool(self.presets_data.get("show_startup_guide", True)))
        self.var_highlight_sec = tk.StringVar(value="30s")
        self.var_replay_only = tk.BooleanVar(value=False)
        self.var_record_mic = tk.BooleanVar(value=False)
        self.var_mic_device = tk.StringVar(value="")
        self.var_mic_mode_label = tk.StringVar(value=MIC_MODE_LABELS["mix"])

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
            v = int(self.var_bitrate.get())
            self.var_bitrate_display.set(f"{v} Mbps")
            if hasattr(self, "slider_bitrate") and int(round(self.slider_bitrate.get())) != v:
                self.slider_bitrate.set(v)
        except Exception:
            self.var_bitrate_display.set("-- Mbps")

    # ---- Theme Switching ----

    def _on_theme_segment(self, val: str) -> None:
        target = val.strip().lower()
        if target in ("dark", "light") and target != self.theme_name:
            self.theme_name = target
            self.presets_data["ui_theme"] = target
            try:
                save_presets(self.presets_data)
            except Exception:
                pass
            ctk.set_appearance_mode(target)
            self._paint_raw_tk_theme()
            self._sync_windows_titlebar()

    def _paint_raw_tk_theme(self) -> None:
        if hasattr(self, "connect_menu"):
            self.connect_menu.configure(
                bg=self._c("raised"),
                fg=self._c("text_primary"),
                activebackground=self._c("btn_primary_bg"),
                activeforeground=self._c("btn_primary_fg"),
                disabledforeground=self._c("btn_disabled_fg"),
                relief="flat",
                bd=1,
            )
        if hasattr(self, "ed_canvas"):
            self.ed_canvas.configure(
                bg=self._c("recessed"),
                highlightbackground=self._c("border"),
                highlightcolor=self._c("border"),
            )
            if self._ed_preview_photo is None:
                self._ed_draw_empty_canvas()
        if hasattr(self, "ed_timeline"):
            self.ed_timeline.configure(
                bg=self._c("recessed"),
                highlightbackground=self._c("border_strong"),
                highlightcolor=self._c("text_primary"),
            )
            self._ed_draw_timeline()
            inp_str = self.var_ed_input.get().strip()
            if inp_str and Path(inp_str).is_file():
                self._ed_render_waveform_async(Path(inp_str))
        for lb_name in ("lst_segments", "lst_clips"):
            if hasattr(self, lb_name):
                getattr(self, lb_name).configure(
                    bg=self._c("recessed"),
                    fg=self._c("text_primary"),
                    selectbackground=self._c("listbox_sel_bg"),
                    selectforeground=self._c("listbox_sel_fg"),
                    highlightbackground=self._c("border"),
                    highlightcolor=self._c("border_strong"),
                )
        self._paint_nav_buttons()
        self._paint_preset_buttons()
        self._paint_connection_badge()
        self._paint_thermal_state()
        self._paint_rec_tally()
        if hasattr(self, "seg_theme"):
            self.seg_theme.set("Dark" if self.theme_name == "dark" else "Light")

    # ---- Shell Construction ----

    def _build_ui(self) -> None:
        self._build_sidebar()

        # Vertical hairline divider between sidebar and main workspace
        ctk.CTkFrame(self, width=1, fg_color=C["border"], corner_radius=0).pack(side="left", fill="y")

        self.view_container = ctk.CTkFrame(self, fg_color=C["app"], corner_radius=0)
        self.view_container.pack(side="left", fill="both", expand=True)

        self.view_recorder = ctk.CTkFrame(self.view_container, fg_color=C["app"], corner_radius=0)
        self.view_editor = ctk.CTkFrame(self.view_container, fg_color=C["app"], corner_radius=0)
        self.view_guide = ctk.CTkFrame(self.view_container, fg_color=C["app"], corner_radius=0)

        self._build_recorder_view(self.view_recorder)
        self._build_editor_view(self.view_editor)
        self._build_guide_view(self.view_guide)

    def _build_sidebar(self) -> None:
        sb = ctk.CTkFrame(self, width=244, fg_color=C["sidebar"], corner_radius=0)
        sb.pack(side="left", fill="y")
        sb.pack_propagate(False)

        # Brand block
        brand = ctk.CTkFrame(sb, fg_color="transparent")
        brand.pack(fill="x", padx=16, pady=(14, 12))
        if self._brand_ctk_img is not None:
            ctk.CTkLabel(brand, image=self._brand_ctk_img, text="").pack(side="left", padx=(0, 10))
        ctk.CTkLabel(
            brand,
            text="Kurayami",
            font=self._ctk_font(16, "semibold"),
            text_color=C["text_primary"],
        ).pack(side="left")
        ver_chip = ctk.CTkLabel(
            brand,
            text="v3.3",
            font=self._ctk_font(10, "mono"),
            text_color=C["text_muted"],
            fg_color=C["raised"],
            corner_radius=6,
            padx=6,
            pady=2,
        )
        ver_chip.pack(side="right")

        # Navigation stack (strictly B&W)
        nav_wrap = ctk.CTkFrame(sb, fg_color="transparent")
        nav_wrap.pack(fill="x", padx=12, pady=(0, 12))
        ctk.CTkLabel(
            nav_wrap,
            text="Workspace",
            font=self._ctk_font(11),
            text_color=C["text_muted"],
            anchor="w",
        ).pack(fill="x", padx=8, pady=(0, 6))

        for key, label in (
            ("recorder", "Recorder"),
            ("editor", "Lossless Trimmer"),
            ("guide", "Setup Guide"),
        ):
            btn = ctk.CTkButton(
                nav_wrap,
                text=label,
                command=lambda k=key: self._switch_view(k),
                height=36,
                corner_radius=8,
                anchor="w",
                font=self._ctk_font(13, "semibold"),
                border_width=0,
            )
            btn.pack(fill="x", pady=2)
            self._nav_buttons[key] = btn

        # Device Hardware Card (escrcpy-inspired sidebar anchor)
        ctk.CTkLabel(
            sb,
            text="Device",
            font=self._ctk_font(11),
            text_color=C["text_muted"],
            anchor="w",
        ).pack(fill="x", padx=20, pady=(4, 6))

        dev_card = self._make_card(sb, corner_radius=12)
        dev_card.pack(fill="x", padx=12, pady=(0, 12))

        status_row = ctk.CTkFrame(dev_card, fg_color="transparent")
        status_row.pack(fill="x", padx=12, pady=(12, 8))
        self.lbl_conn_dot = ctk.CTkLabel(
            status_row,
            text="●",
            font=self._ctk_font(12),
            text_color=C["dot_idle"],
            width=14,
        )
        self.lbl_conn_dot.pack(side="left", padx=(0, 6))
        self.lbl_device_badge = ctk.CTkLabel(
            status_row,
            text="Checking USB",
            font=self._ctk_font(12, "semibold"),
            text_color=C["text_primary"],
            anchor="w",
        )
        self.lbl_device_badge.pack(side="left", fill="x", expand=True)

        self.cmb_device = self._bw_option_menu(
            dev_card,
            variable=self.var_device,
            values=["No phone detected"],
            height=30,
        )
        self.cmb_device.pack(fill="x", padx=12, pady=(0, 8))

        # Optional Phone Battery & Temp Telemetry row (toggled by temp HUD switch)
        self.temp_hud_frame = ctk.CTkFrame(
            dev_card,
            fg_color=C["recessed"],
            corner_radius=8,
            border_width=1,
            border_color=C["border"],
            cursor="hand2",
        )
        self.temp_hud_frame.pack(fill="x", padx=12, pady=(0, 8))
        self.lbl_temp_dot = ctk.CTkLabel(
            self.temp_hud_frame,
            text="●",
            font=self._ctk_font(10),
            text_color=C["dot_idle"],
            width=12,
        )
        self.lbl_temp_dot.pack(side="left", padx=(8, 4), pady=5)
        self.lbl_temp_hud = ctk.CTkLabel(
            self.temp_hud_frame,
            text="Phone --% · --.-°C",
            font=self._ctk_font(11, "mono"),
            text_color=C["text_muted"],
            anchor="w",
        )
        self.lbl_temp_hud.pack(side="left", fill="x", expand=True, padx=(0, 8), pady=5)
        for w in (self.temp_hud_frame, self.lbl_temp_dot, self.lbl_temp_hud):
            w.bind("<Button-1>", lambda *_: self._fetch_phone_temp_once())

        dev_btns = ctk.CTkFrame(dev_card, fg_color="transparent")
        dev_btns.pack(fill="x", padx=12, pady=(0, 12))
        dev_btns.columnconfigure(0, weight=1, uniform="db")
        dev_btns.columnconfigure(1, weight=1, uniform="db")

        self.btn_refresh = self._bw_sec_btn(dev_btns, text="Refresh", command=self.refresh_devices, height=30)
        self.btn_refresh.grid(row=0, column=0, sticky="ew", padx=(0, 4))

        self.btn_connect_menu = self._bw_sec_btn(
            dev_btns,
            text="Wireless ▾",
            command=self._popup_connect_menu,
            height=30,
        )
        self.btn_connect_menu.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        self.connect_menu = tk.Menu(self, tearoff=0, font=self._tk_font(9), postcommand=self._refresh_connect_menu_labels)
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

        # Quick hotkey keycap reference (signature detail)
        hk_card = ctk.CTkFrame(sb, fg_color="transparent")
        hk_card.pack(fill="x", padx=20, pady=(4, 0))
        for k_txt, desc in (("F9", "Start / stop"), ("F10", "Save highlight")):
            hr = ctk.CTkFrame(hk_card, fg_color="transparent")
            hr.pack(fill="x", pady=2)
            ctk.CTkLabel(
                hr,
                text=k_txt,
                font=self._ctk_font(10, "mono"),
                text_color=C["text_primary"],
                fg_color=C["raised"],
                corner_radius=5,
                width=36,
                height=20,
            ).pack(side="left", padx=(0, 8))
            ctk.CTkLabel(
                hr,
                text=desc,
                font=self._ctk_font(11),
                text_color=C["text_muted"],
                anchor="w",
            ).pack(side="left")

        # Footer: Appearance switcher (strictly B&W)
        footer = ctk.CTkFrame(sb, fg_color="transparent")
        footer.pack(side="bottom", fill="x", padx=12, pady=14)
        ctk.CTkLabel(
            footer,
            text="Appearance",
            font=self._ctk_font(11),
            text_color=C["text_muted"],
            anchor="w",
        ).pack(fill="x", padx=4, pady=(0, 6))
        self.seg_theme = BWSegmentedButton(
            footer,
            values=["Dark", "Light"],
            command=self._on_theme_segment,
            height=30,
        )
        self.seg_theme.set("Dark" if self.theme_name == "dark" else "Light")
        self.seg_theme.pack(fill="x")

    def _popup_connect_menu(self) -> None:
        try:
            x = self.btn_connect_menu.winfo_rootx()
            y = self.btn_connect_menu.winfo_rooty() + self.btn_connect_menu.winfo_height() + 4
            self.connect_menu.tk_popup(x, y)
        finally:
            try:
                self.connect_menu.grab_release()
            except Exception:
                pass

    def _paint_nav_buttons(self) -> None:
        for key, btn in self._nav_buttons.items():
            if key == self.active_view:
                btn.configure(
                    fg_color=C["btn_primary_bg"],
                    hover_color=C["btn_primary_hover"],
                    text_color=C["btn_primary_fg"],
                )
            else:
                btn.configure(
                    fg_color="transparent",
                    hover_color=C["btn_ghost_hover"],
                    text_color=C["text_secondary"],
                )

    def _switch_view(self, name: str, cached_devices: Optional[List[AdbDevice]] = None) -> None:
        if name not in ("recorder", "editor", "guide"):
            name = "recorder"
        self.active_view = name
        for v in (self.view_recorder, self.view_editor, self.view_guide):
            v.pack_forget()
        if name == "recorder":
            self.view_recorder.pack(fill="both", expand=True)
        elif name == "editor":
            self.view_editor.pack(fill="both", expand=True)
            self.after(20, self._ed_draw_timeline)
        else:
            self.view_guide.pack(fill="both", expand=True)
            self._guide_run_checks(cached_devices=cached_devices)
        self._paint_nav_buttons()

    def _bind_editor_keys(self) -> None:
        def _on_key(event: tk.Event) -> None:
            if self.active_view != "editor":
                return
            if isinstance(event.widget, (tk.Entry, tk.Text)):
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

    def _build_recorder_view(self, parent: ctk.CTkFrame) -> None:
        # Pinned bottom Transport Dock (pack bottom first)
        self._build_recorder_dock(parent)

        # Collapsible Live Log drawer host (permanent slot above dock; zero height when closed)
        self._log_host = ctk.CTkFrame(parent, fg_color=C["sidebar"], corner_radius=0, height=0)
        self._log_host.pack(side="bottom", fill="x")

        self.log_drawer = ctk.CTkFrame(self._log_host, fg_color=C["sidebar"], corner_radius=0)
        ctk.CTkFrame(self.log_drawer, height=1, fg_color=C["border"], corner_radius=0).pack(fill="x")
        log_hdr = ctk.CTkFrame(self.log_drawer, fg_color="transparent")
        log_hdr.pack(fill="x", padx=20, pady=(6, 4))
        ctk.CTkLabel(
            log_hdr,
            text="Live log",
            font=self._ctk_font(11, "semibold"),
            text_color=C["text_secondary"],
        ).pack(side="left")
        self._bw_ghost_btn(log_hdr, text="Hide", command=self._toggle_log_drawer, height=24, width=52).pack(side="right")
        self._bw_ghost_btn(log_hdr, text="Clear", command=self._clear_log, height=24, width=52).pack(side="right", padx=(0, 4))
        self.txt_log = ctk.CTkTextbox(
            self.log_drawer,
            height=84,
            font=self._ctk_font(11, "mono"),
            fg_color=C["recessed"],
            text_color=C["text_secondary"],
            border_color=C["border"],
            border_width=1,
            corner_radius=8,
            wrap="word",
        )
        self.txt_log.pack(fill="x", padx=20, pady=(0, 8))
        self.txt_log.configure(state="disabled")

        # Main scrollable studio canvas
        self.rec_scroll = ctk.CTkScrollableFrame(
            parent,
            fg_color=C["app"],
            corner_radius=0,
            scrollbar_button_color=C["border_strong"],
            scrollbar_button_hover_color=C["text_muted"],
        )
        self.rec_scroll.pack(fill="both", expand=True)
        body = ctk.CTkFrame(self.rec_scroll, fg_color="transparent")
        body.pack(fill="x", padx=16, pady=(8, 12))

        # Inline Thermal Warning banner (hidden unless warm/hot)
        self.thermal_banner = ctk.CTkFrame(
            body,
            fg_color=C["card"],
            border_color=C["warning"],
            border_width=1,
            corner_radius=12,
        )
        self.lbl_thermal_dot = ctk.CTkLabel(
            self.thermal_banner,
            text="●",
            font=self._ctk_font(12),
            text_color=C["warning"],
            width=16,
        )
        self.lbl_thermal_dot.pack(side="left", padx=(14, 6), pady=10)
        self.lbl_thermal_warn = ctk.CTkLabel(
            self.thermal_banner,
            text="",
            font=self._ctk_font(12, "semibold"),
            text_color=C["warning"],
            anchor="w",
        )
        self.lbl_thermal_warn.pack(side="left", fill="x", expand=True, pady=10)
        self._bw_ghost_btn(
            self.thermal_banner,
            text="Dismiss",
            command=lambda: self.thermal_banner.pack_forget(),
            height=28,
            width=70,
        ).pack(side="right", padx=(6, 12), pady=8)
        self._bw_sec_btn(
            self.thermal_banner,
            text="Switch to Cool (720p)",
            command=self._switch_to_cool_preset,
            height=28,
        ).pack(side="right", pady=8)

        # ---- Quality Preset Strip Card ----
        preset_card = self._make_card(body)
        preset_card.pack(fill="x", pady=(0, 8))
        self._preset_card = preset_card

        p_hdr = ctk.CTkFrame(preset_card, fg_color="transparent")
        p_hdr.pack(fill="x", padx=14, pady=(8, 4))

        p_left = ctk.CTkFrame(p_hdr, fg_color="transparent")
        p_left.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(
            p_left,
            text="Quality preset",
            font=self._ctk_font(13, "semibold"),
            text_color=C["text_primary"],
            anchor="w",
        ).pack(fill="x")
        ctk.CTkLabel(
            p_left,
            textvariable=self.var_preset_hint,
            font=self._ctk_font(11, "mono"),
            text_color=C["text_muted"],
            anchor="w",
        ).pack(fill="x", pady=(1, 0))

        p_right = ctk.CTkFrame(p_hdr, fg_color="transparent")
        p_right.pack(side="right")
        self.cmb_opt = self._bw_option_menu(
            p_right,
            variable=self.var_opt_label,
            values=list(OPT_LABELS.values()),
            width=225,
            height=30,
            command=lambda _v: self._on_optimization_mode_changed(),
        )
        self.cmb_opt.pack(side="left", padx=(0, 8))
        self._bw_sec_btn(
            p_right,
            text="Save Preset",
            command=self._save_current_preset,
            height=30,
            width=96,
        ).pack(side="left")

        self.preset_grid = ctk.CTkFrame(preset_card, fg_color="transparent")
        self.preset_grid.pack(fill="x", padx=12, pady=(0, 8))
        self._rebuild_preset_grid()

        # ---- 2-Column Option Cards Grid ----
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.pack(fill="x", pady=(0, 8))
        grid.columnconfigure(0, weight=1, uniform="rec_col")
        grid.columnconfigure(1, weight=1, uniform="rec_col")

        # Card 1 (Top-Left): Video & capture
        c_video = self._make_card(grid)
        c_video.grid(row=0, column=0, sticky="nsew", padx=(0, 5), pady=(0, 8))
        v_in = ctk.CTkFrame(c_video, fg_color="transparent")
        v_in.pack(fill="both", expand=True, padx=14, pady=10)
        ctk.CTkLabel(
            v_in,
            text="Video & capture",
            font=self._ctk_font(13, "semibold"),
            text_color=C["text_primary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        self.seg_max_size = self._labeled_seg(
            v_in,
            "Max size (pixels)",
            ["Native", "1920", "1600", "1280", "720"],
            SIZE_VAL_TO_UI.get(self.var_max_size.get(), "1920"),
            lambda val: self.var_max_size.set(SIZE_UI_TO_VAL.get(val, "1920")),
        )
        self.seg_fps = self._labeled_seg(
            v_in,
            "Frame rate (fps)",
            ["30", "60", "90", "120"],
            self.var_fps.get() if self.var_fps.get() in ("30", "60", "90", "120") else "60",
            lambda val: self.var_fps.set(val),
        )

        # Bitrate slider row
        br_box = ctk.CTkFrame(v_in, fg_color="transparent")
        br_box.pack(fill="x", pady=(0, 6))
        br_hdr = ctk.CTkFrame(br_box, fg_color="transparent")
        br_hdr.pack(fill="x", pady=(0, 4))
        ctk.CTkLabel(
            br_hdr,
            text="Video bitrate",
            font=self._ctk_font(11),
            text_color=C["text_secondary"],
        ).pack(side="left")
        ctk.CTkLabel(
            br_hdr,
            textvariable=self.var_bitrate_display,
            font=self._ctk_font(11, "mono"),
            text_color=C["text_primary"],
        ).pack(side="right")
        self.slider_bitrate = ctk.CTkSlider(
            br_box,
            from_=4,
            to=50,
            number_of_steps=46,
            height=18,
            fg_color=C["slider_track"],
            progress_color=C["btn_primary_bg"],
            button_color=C["btn_primary_bg"],
            button_hover_color=C["btn_primary_hover"],
            command=lambda val: self.var_bitrate.set(int(round(val))),
        )
        self.slider_bitrate.set(int(self.var_bitrate.get()))
        self.slider_bitrate.pack(fill="x")

        self.seg_vcodec = self._labeled_seg(
            v_in,
            "Video codec",
            ["H.264", "H.265", "AV1"],
            VCODEC_VAL_TO_UI.get(self.var_vcodec.get(), "H.264"),
            lambda val: self.var_vcodec.set(VCODEC_UI_TO_VAL.get(val, "h264")),
        )
        self.seg_orient = self._labeled_seg(
            v_in,
            "Orientation lock",
            ["@270", "@90", "@0", "Auto"],
            ORIENT_VAL_TO_UI.get(self.var_orient.get(), "@270"),
            lambda val: self.var_orient.set(ORIENT_UI_TO_VAL.get(val, "@270")),
        )

        bot_pair = ctk.CTkFrame(v_in, fg_color="transparent")
        bot_pair.pack(fill="x")
        bot_pair.columnconfigure(0, weight=2)
        bot_pair.columnconfigure(1, weight=3)

        cont_col = ctk.CTkFrame(bot_pair, fg_color="transparent")
        cont_col.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.seg_container = self._labeled_seg(
            cont_col,
            "Container",
            ["MKV", "MP4"],
            CONTAINER_VAL_TO_UI.get(self.var_container.get(), "MKV"),
            lambda val: self.var_container.set(CONTAINER_UI_TO_VAL.get(val, "mkv")),
            pady=(0, 0),
        )

        kf_col = ctk.CTkFrame(bot_pair, fg_color="transparent")
        kf_col.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self.seg_iframe = self._labeled_seg(
            kf_col,
            "Keyframe (s)",
            ["0", "1", "2", "5"],
            self.var_iframe.get() if self.var_iframe.get() in ("0", "1", "2", "5") else "1",
            lambda val: self.var_iframe.set(val),
            pady=(0, 0),
        )

        # Card 2 (Top-Right): Capture behavior (colored ON/OFF switches)
        c_beh = self._make_card(grid)
        c_beh.grid(row=0, column=1, sticky="nsew", padx=(5, 0), pady=(0, 8))
        b_in = ctk.CTkFrame(c_beh, fg_color="transparent")
        b_in.pack(fill="both", expand=True, padx=14, pady=10)
        ctk.CTkLabel(
            b_in,
            text="Capture behavior",
            font=self._ctk_font(13, "semibold"),
            text_color=C["text_primary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 6))

        self._switch_row(b_in, "No preview window", self.var_headless, "saves CPU/battery")
        self._switch_row(b_in, "Convert to MP4 when done", self.var_remux, "lossless remux")
        self._switch_row(b_in, "Auto-reconnect on drop", self.var_auto_reconnect)
        self._switch_row(b_in, "Keep screen awake", self.var_stay_awake)
        self._switch_row(b_in, "Low-lag mode", self.var_low_lag_record_only, "zero video buffer")
        self._switch_row(b_in, "Upscale 720p to 1080p", self.var_upscale_720p)
        self._make_divider(b_in, pady=(6, 6))
        self._switch_row(b_in, "Global hotkeys (F9 / F10)", self.var_hotkeys_beep, "with beep", command=self._sync_hotkeys)
        self._switch_row(b_in, "Phone temp & battery HUD", self.var_show_temp_hud, command=self._sync_temp_hud)
        self._switch_row(b_in, "Replay buffer only", self.var_replay_only, "highlights only")

        # Card 3 (Bottom-Left): Audio & microphone
        c_aud = self._make_card(grid)
        c_aud.grid(row=1, column=0, sticky="nsew", padx=(0, 6))
        a_in = ctk.CTkFrame(c_aud, fg_color="transparent")
        a_in.pack(fill="both", expand=True, padx=16, pady=14)
        ctk.CTkLabel(
            a_in,
            text="Audio & microphone",
            font=self._ctk_font(13, "semibold"),
            text_color=C["text_primary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        self._switch_row(a_in, "Record game sound", self.var_audio, "Internal Android audio")
        self._switch_row(a_in, "Hear game on phone too", self.var_audio_dup)

        ac_row = ctk.CTkFrame(a_in, fg_color="transparent")
        ac_row.pack(fill="x", pady=(6, 0))
        ac_row.columnconfigure(0, weight=1)
        ac_row.columnconfigure(1, weight=1)
        ac_l = ctk.CTkFrame(ac_row, fg_color="transparent")
        ac_l.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.seg_acodec = self._labeled_seg(
            ac_l,
            "Audio codec",
            ["Auto", "Opus", "AAC", "FLAC"],
            ACODEC_VAL_TO_UI.get(self.var_acodec.get(), "Auto"),
            lambda val: self.var_acodec.set(ACODEC_UI_TO_VAL.get(val, "auto")),
            pady=(0, 0),
        )
        ac_r = ctk.CTkFrame(ac_row, fg_color="transparent")
        ac_r.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        self.seg_abitrate = self._labeled_seg(
            ac_r,
            "Audio bitrate (kbps)",
            ["128", "192", "256", "320"],
            self.var_abitrate.get() if self.var_abitrate.get() in ("128", "192", "256", "320") else "192",
            lambda val: self.var_abitrate.set(val),
            pady=(0, 0),
        )

        self._make_divider(a_in, pady=(10, 8))
        self._switch_row(a_in, "Laptop microphone", self.var_record_mic)

        mic_pick = ctk.CTkFrame(a_in, fg_color="transparent")
        mic_pick.pack(fill="x", pady=(4, 8))
        self.cmb_mic = self._bw_combobox(mic_pick, variable=self.var_mic_device, values=[""], height=30)
        self.cmb_mic.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self._bw_sec_btn(mic_pick, text="Scan Mics", command=self._scan_mics, height=30, width=88).pack(side="right")

        cur_mic_key = MIC_MODE_LABEL_TO_KEY.get(self.var_mic_mode_label.get(), "mix")
        self.seg_mic_mode = self._labeled_seg(
            a_in,
            "Mic track routing",
            ["Mix 1 track", "Separate 2 tracks"],
            MIC_TRACK_KEY_TO_UI.get(cur_mic_key, "Mix 1 track"),
            lambda val: self.var_mic_mode_label.set(MIC_MODE_LABELS[MIC_TRACK_UI_TO_KEY.get(val, "mix")]),
            pady=(0, 0),
        )

        # Card 4 (Bottom-Right): Storage & cloud
        c_sto = self._make_card(grid)
        c_sto.grid(row=1, column=1, sticky="nsew", padx=(6, 0))
        s_in = ctk.CTkFrame(c_sto, fg_color="transparent")
        s_in.pack(fill="both", expand=True, padx=16, pady=14)
        ctk.CTkLabel(
            s_in,
            text="Storage & cloud",
            font=self._ctk_font(13, "semibold"),
            text_color=C["text_primary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            s_in,
            text="Save folder",
            font=self._ctk_font(11),
            text_color=C["text_secondary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 4))
        self._bw_entry(s_in, variable=self.var_out_dir, font=self._ctk_font(11, "mono")).pack(fill="x", pady=(0, 6))

        dir_btns = ctk.CTkFrame(s_in, fg_color="transparent")
        dir_btns.pack(fill="x")
        dir_btns.columnconfigure(0, weight=1, uniform="dirb")
        dir_btns.columnconfigure(1, weight=1, uniform="dirb")
        self._bw_sec_btn(dir_btns, text="Browse", command=self._choose_out_dir, height=30).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._bw_sec_btn(dir_btns, text="Open Folder", command=self._open_out_dir, height=30).grid(row=0, column=1, sticky="ew", padx=(4, 0))

        self._make_divider(s_in, pady=(12, 8))
        self._switch_row(
            s_in,
            "Use Google Drive only",
            self.var_gdrive_move,
            "Auto-upload & delete local copy (0 MB on PC)",
        )

        ctk.CTkLabel(
            s_in,
            text="Remote path",
            font=self._ctk_font(11),
            text_color=C["text_secondary"],
            anchor="w",
        ).pack(fill="x", pady=(6, 4))
        self._bw_entry(s_in, variable=self.var_gdrive_remote, font=self._ctk_font(11, "mono")).pack(fill="x", pady=(0, 6))

        self.lbl_queue_status = ctk.CTkLabel(
            s_in,
            text="Queue empty",
            font=self._ctk_font(11, "mono"),
            text_color=C["text_muted"],
            anchor="w",
        )
        self.lbl_queue_status.pack(fill="x", pady=(0, 8))

        gd_btns = ctk.CTkFrame(s_in, fg_color="transparent")
        gd_btns.pack(fill="x")
        gd_btns.columnconfigure(0, weight=1, uniform="gdb")
        gd_btns.columnconfigure(1, weight=1, uniform="gdb")
        gd_btns.columnconfigure(2, weight=1, uniform="gdb")
        self._bw_sec_btn(gd_btns, text="Setup GDrive", command=self._launch_gdrive_setup, height=30).grid(row=0, column=0, sticky="ew", padx=(0, 3))
        self.btn_upload_all = self._bw_sec_btn(gd_btns, text="Upload / Flush", command=self._upload_existing_clips, height=30)
        self.btn_upload_all.grid(row=0, column=1, sticky="ew", padx=3)
        self._bw_sec_btn(gd_btns, text="Open GDrive", command=self._open_gdrive_folder, height=30).grid(row=0, column=2, sticky="ew", padx=(3, 0))

        # ---- Collapsible Advanced Card ----
        adv_card = self._make_card(body)
        adv_card.pack(fill="x")
        self.btn_adv_toggle = self._bw_ghost_btn(
            adv_card,
            text="▸ Advanced  ·  Router IP, HW encoder, bitrate mode & command preview",
            command=self._toggle_advanced_panel,
            height=36,
            anchor="w",
            font=self._ctk_font(12, "semibold"),
        )
        self.btn_adv_toggle.pack(fill="x", padx=8, pady=4)

        self.adv_panel = ctk.CTkFrame(adv_card, fg_color="transparent")
        self._make_divider(self.adv_panel, pady=(0, 10))

        adv_r1 = ctk.CTkFrame(self.adv_panel, fg_color="transparent")
        adv_r1.pack(fill="x", padx=16, pady=(0, 8))
        ctk.CTkLabel(adv_r1, text="Router IP", font=self._ctk_font(12), text_color=C["text_secondary"]).pack(side="left", padx=(0, 8))
        self._bw_entry(adv_r1, variable=self.var_saved_router_ip, width=160, font=self._ctk_font(11, "mono")).pack(side="left", padx=(0, 6))
        self._bw_sec_btn(adv_r1, text="Save IP", command=self._save_router_ip, height=30, width=76).pack(side="left", padx=(0, 16))
        ctk.CTkLabel(adv_r1, text="Bitrate mode", font=self._ctk_font(12), text_color=C["text_secondary"]).pack(side="left", padx=(0, 8))
        self._bw_option_menu(
            adv_r1,
            variable=self.var_bitrate_mode_label,
            values=list(BITRATE_MODE_LABELS.values()),
            width=220,
            height=30,
        ).pack(side="left", fill="x", expand=True)

        adv_r2 = ctk.CTkFrame(self.adv_panel, fg_color="transparent")
        adv_r2.pack(fill="x", padx=16, pady=(0, 6))
        ctk.CTkLabel(adv_r2, text="HW encoder", font=self._ctk_font(12), text_color=C["text_secondary"]).pack(side="left", padx=(0, 8))
        self.cmb_encoder = self._bw_combobox(adv_r2, variable=self.var_video_encoder, values=[""], height=30)
        self.cmb_encoder.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.btn_detect_enc = self._bw_sec_btn(
            adv_r2, text="Detect Encoders", command=self._detect_encoders_clicked, height=30, width=124
        )
        self.btn_detect_enc.pack(side="left", padx=(0, 4))
        self._bw_ghost_btn(adv_r2, text="Auto", command=lambda: self.var_video_encoder.set(""), height=30, width=54).pack(side="left")

        self.lbl_enc_hint = ctk.CTkLabel(
            self.adv_panel,
            text="Avoids software fallback such as c2.android.avc.encoder",
            font=self._ctk_font(11, "mono"),
            text_color=C["text_muted"],
            anchor="w",
        )
        self.lbl_enc_hint.pack(fill="x", padx=16, pady=(0, 8))

        ctk.CTkLabel(
            self.adv_panel,
            text="Command preview (scrcpy flags)",
            font=self._ctk_font(11),
            text_color=C["text_muted"],
            anchor="w",
        ).pack(fill="x", padx=16, pady=(0, 4))
        self.txt_cmd = ctk.CTkTextbox(
            self.adv_panel,
            height=54,
            font=self._ctk_font(11, "mono"),
            fg_color=C["recessed"],
            text_color=C["text_secondary"],
            border_color=C["border"],
            border_width=1,
            corner_radius=8,
            wrap="word",
        )
        self.txt_cmd.pack(fill="x", padx=16, pady=(0, 14))
        self.txt_cmd.configure(state="disabled")

    def _rebuild_preset_grid(self) -> None:
        for child in self.preset_grid.winfo_children():
            child.destroy()
        self._preset_buttons.clear()
        self._preset_label_to_key.clear()

        presets = list(self.presets_data.get("presets", {}).items())
        for idx, (key, p) in enumerate(presets):
            lbl_full = str(p.get("label") or key).strip()
            self._preset_label_to_key[lbl_full] = key
            short_title, short_meta = PRESET_SHORT_META.get(key, (lbl_full[:20], f"{p.get('max_fps', 60)}fps · {p.get('video_bitrate_mbps', 16)}M"))
            r, c = divmod(idx, 3)
            self.preset_grid.columnconfigure(c, weight=1, uniform="pg")
            btn = ctk.CTkButton(
                self.preset_grid,
                text=f"{short_title}\n{short_meta}",
                command=lambda k=key: self._select_preset_key(k),
                height=34,
                corner_radius=8,
                border_width=1,
                font=self._ctk_font(11, "semibold"),
            )
            btn.grid(row=r, column=c, sticky="ew", padx=3, pady=2)
            self._preset_buttons[key] = btn
        self._paint_preset_buttons()

    def _select_preset_key(self, key: str) -> None:
        self.var_preset.set(key)
        self._load_selected_preset()

    def _paint_preset_buttons(self) -> None:
        cur = self.var_preset.get()
        for key, btn in self._preset_buttons.items():
            if key == cur:
                btn.configure(
                    fg_color=C["btn_primary_bg"],
                    hover_color=C["btn_primary_hover"],
                    border_color=C["btn_primary_bg"],
                    text_color=C["btn_primary_fg"],
                )
            else:
                btn.configure(
                    fg_color=C["raised"],
                    hover_color=C["hover"],
                    border_color=C["border_strong"],
                    text_color=C["text_primary"],
                )

    def _build_recorder_dock(self, parent: ctk.CTkFrame) -> None:
        dock = ctk.CTkFrame(parent, fg_color=C["sidebar"], corner_radius=0)
        dock.pack(side="bottom", fill="x")
        ctk.CTkFrame(dock, height=1, fg_color=C["border"], corner_radius=0).pack(fill="x")

        inner = ctk.CTkFrame(dock, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=8)

        # Signature REC tally dot (vermilion only when actively recording)
        self.lbl_rec_tally = ctk.CTkLabel(
            inner,
            text="●",
            font=self._ctk_font(14),
            text_color=C["dot_idle"],
            width=16,
        )
        self.lbl_rec_tally.pack(side="left", padx=(0, 8))

        self.btn_record = self._bw_primary_btn(
            inner,
            text="Start Recording  ·  F9",
            command=self._toggle_recording,
            height=34,
            width=178,
            font=self._ctk_font(12, "semibold"),
        )
        self.btn_record.pack(side="left")

        self.btn_highlight = self._bw_sec_btn(
            inner,
            text="Highlight  ·  F10",
            command=self._save_highlight_clicked,
            height=34,
            width=124,
            state="disabled",
        )
        self.btn_highlight.pack(side="left", padx=(8, 6))

        self._bw_option_menu(
            inner,
            variable=self.var_highlight_sec,
            values=["15s", "30s", "60s", "90s"],
            width=68,
            height=34,
        ).pack(side="left")

        self.btn_log_toggle = self._bw_sec_btn(
            inner,
            text="Log ▾",
            command=self._toggle_log_drawer,
            height=32,
            width=76,
        )
        self.btn_log_toggle.pack(side="right", padx=(10, 0))

        self.lbl_status = ctk.CTkLabel(
            inner,
            textvariable=self.var_status,
            font=self._ctk_font(12, "mono"),
            text_color=C["text_secondary"],
            anchor="e",
        )
        self.lbl_status.pack(side="right", fill="x", expand=True)

    def _paint_rec_tally(self) -> None:
        if not hasattr(self, "lbl_rec_tally"):
            return
        if self._is_recording_ui:
            self.lbl_rec_tally.configure(text_color=C["danger"])
            self.lbl_status.configure(text_color=C["text_primary"])
        else:
            self.lbl_rec_tally.configure(text_color=C["dot_idle"])
            self.lbl_status.configure(text_color=C["text_secondary"])

    def _toggle_log_drawer(self) -> None:
        self._log_open = not self._log_open
        if self._log_open:
            self._log_unread = 0
            self.btn_log_toggle.configure(text="Log ▴")
            self.log_drawer.pack(fill="x")
        else:
            self.btn_log_toggle.configure(text="Log ▾")
            self.log_drawer.pack_forget()
            self._log_host.configure(height=0)

    def _clear_log(self) -> None:
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", "end")
        self.txt_log.configure(state="disabled")

    # ---- View 2: Lossless Trimmer ----

    def _build_editor_view(self, parent: ctk.CTkFrame) -> None:
        outer = ctk.CTkFrame(parent, fg_color="transparent")
        outer.pack(fill="both", expand=True, padx=20, pady=16)

        # File bar card
        top_card = self._make_card(outer)
        top_card.pack(fill="x", pady=(0, 12))
        tb = ctk.CTkFrame(top_card, fg_color="transparent")
        tb.pack(fill="x", padx=14, pady=10)
        ctk.CTkLabel(tb, text="Video", font=self._ctk_font(12), text_color=C["text_secondary"]).pack(side="left", padx=(0, 8))
        self._bw_entry(tb, variable=self.var_ed_input, font=self._ctk_font(11, "mono")).pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._bw_sec_btn(tb, text="Open Video", command=self._ed_browse_input, height=30, width=96).pack(side="left", padx=(0, 6))
        self._bw_primary_btn(tb, text="Load Last Rec", command=self._ed_load_last_recording, height=30, width=112, font=self._ctk_font(12, "semibold")).pack(side="left", padx=(0, 6))
        self._bw_sec_btn(tb, text="Save As", command=self._ed_browse_output, height=30, width=78).pack(side="left")

        # 2-column workspace
        body = ctk.CTkFrame(outer, fg_color="transparent")
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        # Left stage
        left = ctk.CTkFrame(body, fg_color="transparent")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        stage_card = self._make_card(left)
        stage_card.pack(fill="x", pady=(0, 12))
        st_in = ctk.CTkFrame(stage_card, fg_color="transparent")
        st_in.pack(fill="x", padx=14, pady=14)

        self.ed_canvas = tk.Canvas(st_in, width=480, height=270, bd=0, highlightthickness=1)
        self.ed_canvas.pack(anchor="center", pady=(0, 10))
        self._ed_draw_empty_canvas()

        self.ed_timeline = tk.Canvas(st_in, height=52, bd=0, highlightthickness=1, cursor="sb_h_double_arrow")
        self.ed_timeline.pack(fill="x", pady=(0, 6))
        self.ed_timeline.bind("<Button-1>", self._ed_timeline_drag)
        self.ed_timeline.bind("<B1-Motion>", self._ed_timeline_drag)
        self.ed_timeline.bind("<Configure>", lambda *_: self._ed_draw_timeline())

        ctk.CTkLabel(
            st_in,
            textvariable=self.var_ed_timecode,
            font=self._ctk_font(11, "mono"),
            text_color=C["text_secondary"],
            anchor="w",
        ).pack(fill="x", pady=(0, 10))

        tr_row = ctk.CTkFrame(st_in, fg_color="transparent")
        tr_row.pack(fill="x", pady=(0, 6))
        for txt, delta in (("-5s", -5.0), ("-1s", -1.0), ("-0.1s", -0.1)):
            self._bw_sec_btn(tr_row, text=txt, command=lambda d=delta: self._ed_nudge(d), height=28, width=38, font=self._ctk_font(10, "mono")).pack(side="left", padx=(0, 3))
        self._bw_primary_btn(tr_row, text="Preview · Space", command=self._ed_play_ffplay, height=28, width=106, font=self._ctk_font(11, "semibold")).pack(side="left", padx=(1, 4))
        for txt, delta in (("+0.1s", 0.1), ("+1s", 1.0), ("+5s", 5.0)):
            self._bw_sec_btn(tr_row, text=txt, command=lambda d=delta: self._ed_nudge(d), height=28, width=38, font=self._ctk_font(10, "mono")).pack(side="left", padx=(0, 3))
        self._bw_sec_btn(tr_row, text="Snapshot", command=self._ed_capture_snapshot, height=28, width=74, font=self._ctk_font(11)).pack(side="right")

        cut_row = ctk.CTkFrame(st_in, fg_color="transparent")
        cut_row.pack(fill="x")
        for txt, cmd in (
            ("Start · I", self._ed_set_seg_start),
            ("End · O", self._ed_set_seg_end),
            ("Split · S", self._ed_split_segment),
            ("+ Segment", self._ed_add_segment),
            ("Delete", self._ed_delete_segment),
            ("Auto-Trim 2s", self._ed_auto_trim_2s),
        ):
            self._bw_sec_btn(cut_row, text=txt, command=cmd, height=28, width=74, font=self._ctk_font(11)).pack(side="left", padx=(0, 4))

        log_card = self._make_card(left)
        log_card.pack(fill="both", expand=True)
        ctk.CTkLabel(
            log_card,
            text="Editor log",
            font=self._ctk_font(11, "semibold"),
            text_color=C["text_muted"],
            anchor="w",
        ).pack(fill="x", padx=14, pady=(10, 4))
        self.txt_ed_log = ctk.CTkTextbox(
            log_card,
            height=72,
            font=self._ctk_font(11, "mono"),
            fg_color=C["recessed"],
            text_color=C["text_secondary"],
            border_color=C["border"],
            border_width=1,
            corner_radius=8,
            wrap="word",
        )
        self.txt_ed_log.pack(fill="both", expand=True, padx=14, pady=(0, 12))
        self.txt_ed_log.configure(state="disabled")

        # Right inspector
        right = ctk.CTkFrame(body, fg_color="transparent")
        right.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        exp_card = self._make_card(right)
        exp_card.pack(side="bottom", fill="x")
        exp_in = ctk.CTkFrame(exp_card, fg_color="transparent")
        exp_in.pack(fill="x", padx=14, pady=12)

        badge_row = ctk.CTkFrame(exp_in, fg_color=C["recessed"], border_color=C["border"], border_width=1, corner_radius=8)
        badge_row.pack(fill="x", pady=(0, 10))
        self.lbl_mode_dot = ctk.CTkLabel(badge_row, text="●", font=self._ctk_font(11), text_color=C["positive"], width=14)
        self.lbl_mode_dot.pack(side="left", padx=(10, 4), pady=6)
        self.lbl_mode_badge = ctk.CTkLabel(
            badge_row,
            textvariable=self.var_ed_mode_badge,
            font=self._ctk_font(11, "mono"),
            text_color=C["text_primary"],
            anchor="w",
        )
        self.lbl_mode_badge.pack(side="left", fill="x", expand=True, padx=(0, 10), pady=6)

        exp_btns = ctk.CTkFrame(exp_in, fg_color="transparent")
        exp_btns.pack(fill="x", pady=(0, 6))
        self.btn_ed_export = self._bw_primary_btn(exp_btns, text="Export Lossless", command=self._ed_run_export, height=34, width=128)
        self.btn_ed_export.pack(side="left", padx=(0, 6))
        self.btn_ed_gdrive = self._bw_sec_btn(exp_btns, text="Upload GDrive", command=self._ed_upload_gdrive, height=34, width=106)
        self.btn_ed_gdrive.pack(side="left", padx=(0, 6))
        self._bw_ghost_btn(exp_btns, text="Reset", command=self._ed_reset_filters, height=34, width=60).pack(side="left")

        ctk.CTkLabel(
            exp_in,
            textvariable=self.var_ed_status,
            font=self._ctk_font(11),
            text_color=C["text_muted"],
            anchor="w",
            wraplength=320,
            justify="left",
        ).pack(fill="x")

        sub_card = self._make_card(right)
        sub_card.pack(fill="both", expand=True, pady=(0, 12))
        self.seg_ed_sub = BWSegmentedButton(
            sub_card,
            values=["Cuts & Tracks", "Merge Clips"],
            command=lambda val: self._switch_ed_subtab("clips" if val == "Merge Clips" else "cuts"),
            height=34,
        )
        self.seg_ed_sub.set("Cuts & Tracks")
        self.seg_ed_sub.pack(fill="x", padx=14, pady=(14, 10))

        self.sub_body = ctk.CTkFrame(sub_card, fg_color="transparent")
        self.sub_body.pack(fill="both", expand=True, padx=14, pady=(0, 14))

        # Panel 1: Cuts & Tracks
        self.panel_cuts = ctk.CTkFrame(self.sub_body, fg_color="transparent")
        ctk.CTkLabel(self.panel_cuts, text="Cut segments", font=self._ctk_font(12, "semibold"), text_color=C["text_primary"], anchor="w").pack(fill="x", pady=(0, 6))
        self.lst_segments = tk.Listbox(
            self.panel_cuts,
            height=6,
            font=self._tk_font(9, "mono"),
            activestyle="none",
            exportselection=False,
            bd=0,
            highlightthickness=1,
            relief="flat",
        )
        self.lst_segments.pack(fill="x", pady=(0, 8))
        self.lst_segments.bind("<<ListboxSelect>>", self._ed_on_segment_selected)

        self._switch_row(self.panel_cuts, "Merge all segments into 1 video", self.var_ed_merge_segs, pady=(0, 6))
        self._make_divider(self.panel_cuts, pady=(4, 8))
        ctk.CTkLabel(self.panel_cuts, text="Tracks / streams", font=self._ctk_font(12, "semibold"), text_color=C["text_primary"], anchor="w").pack(fill="x", pady=(0, 6))
        self.tracks_frame = ctk.CTkScrollableFrame(self.panel_cuts, fg_color=C["recessed"], corner_radius=8)
        self.tracks_frame.pack(fill="both", expand=True)
        ctk.CTkLabel(self.tracks_frame, text="Open a video to inspect tracks.", font=self._ctk_font(11), text_color=C["text_muted"]).pack(anchor="w", padx=8, pady=8)

        # Panel 2: Merge Clips
        self.panel_clips = ctk.CTkFrame(self.sub_body, fg_color="transparent")
        ctk.CTkLabel(self.panel_clips, text="Append clips after cut output", font=self._ctk_font(12, "semibold"), text_color=C["text_primary"], anchor="w").pack(fill="x", pady=(0, 6))
        self.lst_clips = tk.Listbox(
            self.panel_clips,
            height=8,
            font=self._tk_font(9, "mono"),
            activestyle="none",
            exportselection=False,
            bd=0,
            highlightthickness=1,
            relief="flat",
        )
        self.lst_clips.pack(fill="both", expand=True, pady=(0, 10))
        c_btns = ctk.CTkFrame(self.panel_clips, fg_color="transparent")
        c_btns.pack(fill="x")
        for txt, cmd in (
            ("+ Add Clip", self._ed_add_clip),
            ("Up", lambda: self._ed_move_clip(-1)),
            ("Down", lambda: self._ed_move_clip(1)),
            ("Remove", self._ed_remove_clip),
        ):
            self._bw_sec_btn(c_btns, text=txt, command=cmd, height=30, width=72).pack(side="left", padx=(0, 4))

        self._switch_ed_subtab("cuts")

    def _switch_ed_subtab(self, key: str) -> None:
        self.active_ed_subtab = key
        self.panel_cuts.pack_forget()
        self.panel_clips.pack_forget()
        if key == "clips":
            self.panel_clips.pack(fill="both", expand=True)
            self.seg_ed_sub.set("Merge Clips")
        else:
            self.panel_cuts.pack(fill="both", expand=True)
            self.seg_ed_sub.set("Cuts & Tracks")

    def _ed_draw_empty_canvas(self) -> None:
        c = self.ed_canvas
        c.delete("all")
        cw = max(10, c.winfo_width() if c.winfo_width() > 20 else 480)
        ch = max(10, c.winfo_height() if c.winfo_height() > 20 else 270)
        c.create_rectangle(0, 0, cw, ch, fill=self._c("recessed"), outline="")
        c.create_text(
            cw // 2,
            ch // 2 - 10,
            text="No video loaded",
            fill=self._c("text_secondary"),
            font=self._tk_font(11, "semibold"),
        )
        c.create_text(
            cw // 2,
            ch // 2 + 14,
            text="Click Open Video or Load Last Rec to begin",
            fill=self._c("text_muted"),
            font=self._tk_font(9),
        )

    # ---- View 3: Setup Guide ----

    def _build_guide_view(self, parent: ctk.CTkFrame) -> None:
        # Pinned bottom dock
        dock = ctk.CTkFrame(parent, fg_color=C["sidebar"], corner_radius=0)
        dock.pack(side="bottom", fill="x")
        ctk.CTkFrame(dock, height=1, fg_color=C["border"], corner_radius=0).pack(fill="x")
        di = ctk.CTkFrame(dock, fg_color="transparent")
        di.pack(fill="x", padx=24, pady=12)

        sw_row = ctk.CTkFrame(di, fg_color="transparent")
        sw_row.pack(side="left")
        self._color_switch(sw_row, variable=self.var_show_startup_guide).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(
            sw_row,
            text="Show guide on startup when not ready",
            font=self._ctk_font(12),
            text_color=C["text_primary"],
        ).pack(side="left")

        self._bw_primary_btn(
            di,
            text="Continue to Recorder →",
            command=self._guide_continue,
            height=38,
            width=190,
        ).pack(side="right")

        body = ctk.CTkScrollableFrame(
            parent,
            fg_color=C["app"],
            corner_radius=0,
            scrollbar_button_color=C["border_strong"],
            scrollbar_button_hover_color=C["text_muted"],
        )
        body.pack(fill="both", expand=True)
        inner = ctk.CTkFrame(body, fg_color="transparent")
        inner.pack(fill="x", padx=20, pady=12)

        ctk.CTkLabel(
            inner,
            text="Setup Guide",
            font=self._ctk_font(20, "semibold"),
            text_color=C["text_primary"],
            anchor="w",
        ).pack(fill="x")
        ctk.CTkLabel(
            inner,
            text="Verify your connection, choose storage mode, or add a Desktop shortcut before recording.",
            font=self._ctk_font(12),
            text_color=C["text_secondary"],
            anchor="w",
        ).pack(fill="x", pady=(1, 10))

        # System check card
        check_card = self._make_card(inner)
        check_card.pack(fill="x", pady=(0, 10))
        cc_in = ctk.CTkFrame(check_card, fg_color="transparent")
        cc_in.pack(fill="x", padx=16, pady=12)

        chk_hdr = ctk.CTkFrame(cc_in, fg_color="transparent")
        chk_hdr.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(chk_hdr, text="Live system check", font=self._ctk_font(13, "semibold"), text_color=C["text_primary"]).pack(side="left")
        self._bw_sec_btn(chk_hdr, text="Refresh Checks", command=self._guide_run_checks, height=28, width=116).pack(side="right")
        self._make_divider(cc_in, pady=(2, 6))

        for key, label_name in (
            ("scrcpy", "scrcpy & adb"),
            ("phone", "Connected phone"),
            ("ffmpeg", "FFmpeg"),
            ("rclone", "rclone / Google Drive"),
        ):
            row = ctk.CTkFrame(cc_in, fg_color="transparent")
            row.pack(fill="x", pady=3)
            dot = ctk.CTkLabel(row, text="●", font=self._ctk_font(11), text_color=C["dot_idle"], width=16)
            dot.pack(side="left", padx=(0, 6))
            tag = ctk.CTkLabel(
                row,
                text="Waiting",
                font=self._ctk_font(10, "mono"),
                text_color=C["text_secondary"],
                fg_color=C["raised"],
                corner_radius=6,
                width=74,
                height=22,
            )
            tag.pack(side="left", padx=(0, 12))
            ctk.CTkLabel(
                row,
                text=label_name,
                font=self._ctk_font(12, "semibold"),
                text_color=C["text_primary"],
                width=165,
                anchor="w",
            ).pack(side="left", padx=(0, 8))
            detail = ctk.CTkLabel(
                row,
                text="Not checked yet",
                font=self._ctk_font(12),
                text_color=C["text_secondary"],
                anchor="w",
            )
            detail.pack(side="left", fill="x", expand=True)
            self._guide_rows[key] = {"dot": dot, "tag": tag, "detail": detail}

        # Storage & Desktop shortcut card
        gd_card = self._make_card(inner)
        gd_card.pack(fill="x", pady=(0, 10))
        gd_in = ctk.CTkFrame(gd_card, fg_color="transparent")
        gd_in.pack(fill="x", padx=16, pady=12)
        ctk.CTkLabel(gd_in, text="Storage mode & shortcut", font=self._ctk_font(13, "semibold"), text_color=C["text_primary"], anchor="w").pack(fill="x", pady=(0, 6))

        gd_row = ctk.CTkFrame(gd_in, fg_color="transparent")
        gd_row.pack(fill="x")
        self._color_switch(gd_row, variable=self.var_gdrive_move).pack(side="left", padx=(0, 10))
        ctk.CTkLabel(
            gd_row,
            text="Use Google Drive only (auto-upload and delete local copy)",
            font=self._ctk_font(12),
            text_color=C["text_primary"],
        ).pack(side="left")
        self._bw_sec_btn(gd_row, text="Setup Google Drive", command=self._guide_launch_gdrive_setup, height=28, width=142).pack(side="right")

        self._make_divider(gd_in, pady=(8, 8))
        sc_row = ctk.CTkFrame(gd_in, fg_color="transparent")
        sc_row.pack(fill="x")
        self.lbl_guide_shortcut_status = ctk.CTkLabel(
            sc_row,
            text="Pin Kurayami to your Windows Desktop for one-click launching",
            font=self._ctk_font(12),
            text_color=C["text_secondary"],
            anchor="w",
        )
        self.lbl_guide_shortcut_status.pack(side="left", fill="x", expand=True)
        self._bw_sec_btn(sc_row, text="Create Desktop Shortcut", command=self._guide_make_shortcut, height=28, width=170).pack(side="right")

        # 2x2 Quick Instructions grid
        steps_card = self._make_card(inner)
        steps_card.pack(fill="x")
        st_in = ctk.CTkFrame(steps_card, fg_color="transparent")
        st_in.pack(fill="x", padx=16, pady=12)
        ctk.CTkLabel(st_in, text="Quick instructions", font=self._ctk_font(13, "semibold"), text_color=C["text_primary"], anchor="w").pack(fill="x", pady=(0, 8))

        sgrid = ctk.CTkFrame(st_in, fg_color="transparent")
        sgrid.pack(fill="x")
        sgrid.columnconfigure(0, weight=1, uniform="sg")
        sgrid.columnconfigure(1, weight=1, uniform="sg")

        steps = (
            ("01", "Connect your phone", "Enable USB debugging, plug in your cable, and tap Allow. Use Wireless in the sidebar for Wi-Fi or 5 GHz hotspot."),
            ("02", "Global hotkeys (F9 / F10)", "Press F9 anywhere on Windows to start or stop recording. Press F10 while recording to save the last highlight."),
            ("03", "Telemetry & laptop mic", "Enable the battery and temperature HUD inside Capture behavior, or capture a laptop mic mixed or on 2 tracks."),
            ("04", "Lossless Trimmer", "Open Lossless Trimmer for waveform scrubbing, I / O / S cuts, instant copy export, snapshots, and clip concat."),
        )
        for idx, (num, title, text) in enumerate(steps):
            r, c = divmod(idx, 2)
            box = ctk.CTkFrame(sgrid, fg_color=C["recessed"], border_color=C["border"], border_width=1, corner_radius=10)
            box.grid(row=r, column=c, sticky="nsew", padx=(0 if c == 0 else 6, 6 if c == 0 else 0), pady=(0 if r == 0 else 6, 6 if r == 0 else 0))
            hdr = ctk.CTkFrame(box, fg_color="transparent")
            hdr.pack(fill="x", padx=12, pady=(10, 4))
            ctk.CTkLabel(
                hdr,
                text=num,
                font=self._ctk_font(10, "mono"),
                text_color=C["text_primary"],
                fg_color=C["raised"],
                corner_radius=5,
                width=28,
                height=20,
            ).pack(side="left", padx=(0, 8))
            ctk.CTkLabel(hdr, text=title, font=self._ctk_font(12, "semibold"), text_color=C["text_primary"]).pack(side="left")
            ctk.CTkLabel(
                box,
                text=text,
                font=self._ctk_font(11),
                text_color=C["text_secondary"],
                anchor="w",
                justify="left",
                wraplength=340,
            ).pack(fill="x", padx=12, pady=(0, 12))

    def _set_guide_row_status(self, key: str, state: str, tag_text: str, detail_text: str) -> None:
        entry = self._guide_rows.get(key)
        if not entry:
            return
        tone = C[GUIDE_TAG_TONES.get(state, "dot_idle")]
        entry["dot"].configure(text_color=tone)
        entry["tag"].configure(text=tag_text, text_color=tone)
        entry["detail"].configure(text=detail_text)

    def _guide_make_shortcut(self) -> None:
        ok, msg = create_desktop_shortcut(BASE_DIR, "Kurayami")
        self.lbl_guide_shortcut_status.configure(text=msg, text_color=C["positive"] if ok else C["danger"])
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
        devices = cached_devices if cached_devices is not None else list_adb_devices()[0]
        ready_phones = [d for d in devices if d.state == "device"]

        if scrcpy_ok:
            self._set_guide_row_status("scrcpy", "ready", "Ready", "scrcpy and adb found")
        else:
            self._set_guide_row_status("scrcpy", "missing", "Missing", "scrcpy.exe not found (extract into ./scrcpy/)")

        if ready_phones:
            self._set_guide_row_status("phone", "ready", "Ready", f"Connected: {ready_phones[0].display_name}")
        elif devices:
            self._set_guide_row_status("phone", "action", "Action", "Tap Allow USB debugging on your phone")
        else:
            self._set_guide_row_status("phone", "waiting", "Waiting", "Plug in cable or use Wireless in sidebar")

        if ffmpeg_ok:
            self._set_guide_row_status("ffmpeg", "ready", "Ready", "Waveforms, lossless trimming & upscale ready")
        else:
            self._set_guide_row_status("ffmpeg", "optional", "Optional", "MKV recording works; needed for Trimmer")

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

    # ---- Hotkeys & Temp Telemetry ----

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
            if not self.temp_hud_frame.winfo_ismapped():
                self.temp_hud_frame.pack(fill="x", padx=12, pady=(0, 8))
                # Keep action buttons below telemetry row
                try:
                    self.btn_refresh.master.pack_forget()
                    self.btn_refresh.master.pack(fill="x", padx=12, pady=(0, 12))
                except Exception:
                    pass
            self._fetch_phone_temp_once()
        else:
            self.temp_hud_frame.pack_forget()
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
            self._safe_after(0, self._update_temp_hud_label, level, temp_c)

        threading.Thread(target=_worker, daemon=True).start()

    def _poll_phone_temp_hud(self) -> None:
        if not self.var_show_temp_hud.get() or not (self.session and self.session.is_running):
            self._hud_poll_job = None
            return
        self._fetch_phone_temp_once()
        self._hud_poll_job = self.after(15000, self._poll_phone_temp_hud)

    def _paint_thermal_state(self) -> None:
        if not hasattr(self, "lbl_temp_hud"):
            return
        tone_map = {"hot": "danger", "warm": "warning", "normal": "positive", "unknown": "dot_idle"}
        tone = C[tone_map.get(self._thermal_level, "dot_idle")]
        self.lbl_temp_dot.configure(text_color=tone)
        self.lbl_temp_hud.configure(text_color=C["text_muted"] if self._thermal_level == "unknown" else tone)
        b_col = C["danger"] if self._thermal_level == "hot" else C["warning"]
        self.thermal_banner.configure(border_color=b_col)
        self.lbl_thermal_dot.configure(text_color=b_col)
        self.lbl_thermal_warn.configure(text_color=b_col)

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
            self.lbl_thermal_warn.configure(text=f"Phone is hot ({tmp_str}) — consider switching to Cool (720p).")
            if not self.thermal_banner.winfo_ismapped():
                self.thermal_banner.pack(fill="x", pady=(0, 12), before=self._preset_card)
        elif temp_c is not None and temp_c >= 39.0:
            self._thermal_level = "warm"
            self.lbl_temp_hud.configure(text=f"Warm {lvl_str} · {tmp_str}")
            self.lbl_thermal_warn.configure(text=f"Phone warming up ({tmp_str}) — switch to Cool (720p) for long sessions.")
            if not self.thermal_banner.winfo_ismapped():
                self.thermal_banner.pack(fill="x", pady=(0, 12), before=self._preset_card)
        else:
            self._thermal_level = "normal"
            self.lbl_temp_hud.configure(text=f"Phone {lvl_str} · {tmp_str}")
            self.thermal_banner.pack_forget()
        self._paint_thermal_state()

    def _switch_to_cool_preset(self) -> None:
        if "landscape_cool_wireless" in self.presets_data.get("presets", {}):
            self._select_preset_key("landscape_cool_wireless")
            self._log("Switched to Cool / Wireless preset (1280px, 60fps, 8M CBR) to reduce phone heat.")
        else:
            self.var_max_size.set("1280")
            self.seg_max_size.set("1280")
            self.var_bitrate.set(8)
            self.var_bitrate_mode_label.set(BITRATE_MODE_LABELS[2])
        self.thermal_banner.pack_forget()

    def _toggle_advanced_panel(self) -> None:
        self._advanced_open = not self._advanced_open
        if self._advanced_open:
            self.adv_panel.pack(fill="x")
            self.btn_adv_toggle.configure(text="▾ Advanced  ·  Router IP, HW encoder, bitrate mode & command preview")
        else:
            self.adv_panel.pack_forget()
            self.btn_adv_toggle.configure(text="▸ Advanced  ·  Router IP, HW encoder, bitrate mode & command preview")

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
        self._log("Running scrcpy --list-encoders...")

        def _worker() -> None:
            encoders, err = list_scrcpy_encoders(serial=serial)
            self.after(0, self._on_detect_encoders_done, encoders, err)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_detect_encoders_done(self, encoders: List[EncoderInfo], err: Optional[str]) -> None:
        self.btn_detect_enc.configure(state="normal", text="Detect Encoders")
        if err and not encoders:
            self._log(f"Encoder scan failed: {err}")
            self.lbl_enc_hint.configure(text="Scan failed (see Live log)", text_color=C["warning"])
            return
        self.encoders = encoders
        ordered = sorted(encoders, key=lambda e: (not e.is_hw, e.is_alias, e.codec != "h264", e.name))
        self.cmb_encoder.configure(values=[e.name for e in ordered] or [""])
        best_hw = pick_best_hw_encoder(encoders, codec=self.var_vcodec.get() or "h264")
        if best_hw:
            self.var_video_encoder.set(best_hw)
            self.presets_data["preferred_hw_encoder"] = best_hw
            try:
                save_presets(self.presets_data)
            except Exception:
                pass
            self.lbl_enc_hint.configure(text=f"Locked HW encoder: {best_hw}", text_color=C["positive"])
            self._log(f"Detected {len(encoders)} encoders — locked hardware encoder: {best_hw}")
        else:
            self.lbl_enc_hint.configure(text="No HW encoder found for selected codec", text_color=C["warning"])
            self._log(f"Detected {len(encoders)} encoders (no HW match for {self.var_vcodec.get()}).")

    # ---- Connection Badge & Wireless ADB ----

    def _paint_connection_badge(self) -> None:
        if not hasattr(self, "lbl_device_badge"):
            return
        if self._conn_badge_key in CONN_BADGE_MAP:
            text, tone_key = CONN_BADGE_MAP[self._conn_badge_key]
        else:
            text, tone_key = self._conn_badge_text, "dot_idle"
        self.lbl_conn_dot.configure(text_color=C[tone_key])
        self.lbl_device_badge.configure(text=text)

    def _set_connection_badge(self, state: str) -> None:
        self._conn_badge_key = state
        if state not in CONN_BADGE_MAP:
            self._conn_badge_text = state
        self._paint_connection_badge()

    def _refresh_connect_menu_labels(self) -> None:
        saved_ip = self.var_saved_router_ip.get().strip()
        adv_lbl = f"Advanced: set IP manually ({saved_ip})..." if saved_ip else "Advanced: set IP manually..."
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

    def _set_connect_busy(self, busy: bool, label: str = "Working...") -> None:
        if busy:
            self.btn_connect_menu.configure(state="disabled", text=label)
        else:
            self.btn_connect_menu.configure(state="normal", text="Wireless ▾")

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

    def _connect_hotspot_only_clicked(self) -> None:
        self._set_connect_busy(True, "Detecting...")
        self._log("Detecting phone 5 GHz hotspot default gateway via ipconfig...")

        def _worker() -> None:
            gw = detect_hotspot_gateway_ip()
            if not gw:
                self.after(0, self._on_dual_wireless_done, False, None, "", "No default gateway IPv4 found via ipconfig.")
                return
            ok, target, mode, msg = connect_single_wireless(gw, mode="hotspot")
            self.after(0, self._on_dual_wireless_done, ok, target, mode, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _disconnect_wireless_clicked(self) -> None:
        self._set_connect_busy(True, "Closing...")

        def _worker() -> None:
            ok, msg = disconnect_wireless_adb()
            self.after(0, self._on_disconnect_wireless_done, ok, msg)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_disconnect_wireless_done(self, _ok: bool, msg: str) -> None:
        self._set_connect_busy(False)
        self._log(msg)
        self.connection_mode = "usb"
        self.refresh_devices()

    def _on_dual_wireless_done(self, ok: bool, target: Optional[str], mode: str, msg: str) -> None:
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
            self.var_status.set("Wireless connect failed (open Log)")

    def _switch_to_wifi_clicked(self) -> None:
        usb_serial = self._find_usb_serial()
        self._set_connect_busy(True, "Switching...")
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
        self.cmb_mic.configure(values=mics or [""])
        if mics and not self.var_mic_device.get():
            self.var_mic_device.set(mics[0])
        self._log(f"Found {len(mics)} laptop mic(s): {', '.join(mics)}")

    def _save_highlight_clicked(self) -> None:
        if not self.session or not self.session.is_running:
            return
        sec_str = self.var_highlight_sec.get().replace("s", "").strip() or "30"
        sec = int(sec_str)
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
        self._queued_count = len(queued)
        if not hasattr(self, "btn_upload_all"):
            return
        if self._queued_count > 0:
            self.btn_upload_all.configure(text=f"Flush ({self._queued_count})")
            self.lbl_queue_status.configure(text=f"{self._queued_count} clip(s) queued for upload", text_color=C["warning"])
        else:
            self.btn_upload_all.configure(text="Upload / Flush")
            self.lbl_queue_status.configure(text="Queue empty", text_color=C["text_muted"])

    def _upload_existing_clips(self) -> None:
        folder = Path(self.var_out_dir.get().strip() or str(BASE_DIR / "recordings"))
        remote = self.var_gdrive_remote.get().strip() or "gdrive:Kurayami"
        queue_path = folder / GDRIVE_QUEUE_FILENAME
        self.btn_upload_all.configure(state="disabled", text="Uploading...")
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
        self.btn_upload_all.configure(state="normal")
        self._update_queue_button_label()
        self._log(msg)
        if ok:
            self.var_status.set("Uploaded clips to Google Drive")
            messagebox.showinfo("Uploaded to Google Drive", msg)
        else:
            self.var_status.set("GDrive sync deferred (kept locally)")
            messagebox.showwarning("Google Drive Upload", msg)

    def _open_gdrive_folder(self) -> None:
        remote = self.var_gdrive_remote.get().strip() or "gdrive:Kurayami"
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
        if not self._log_open and hasattr(self, "btn_log_toggle"):
            self._log_unread += 1
            self.btn_log_toggle.configure(text=f"Log ({self._log_unread}) ▾")

    def _ed_log(self, msg: str) -> None:
        self.txt_ed_log.configure(state="normal")
        self.txt_ed_log.insert("end", msg + "\n")
        self.txt_ed_log.see("end")
        self.txt_ed_log.configure(state="disabled")

    def _on_optimization_mode_changed(self) -> None:
        mode = OPT_LABEL_TO_KEY.get(self.var_opt_label.get(), "off")
        if mode == "low_lag_gaming":
            self.var_vcodec.set("h264")
            self.seg_vcodec.set("H.264")
            self.var_bitrate.set(16)
            self.var_fps.set("60")
            self.seg_fps.set("60")
            self.var_iframe.set("0")
            self.seg_iframe.set("0")
            self.var_audio_dup.set(False)
            self.var_headless.set(True)
            self._log("Optimization mode: low-lag gaming (priority=0, H.264 16M 60fps).")
        elif mode == "ultra_light_upscale":
            self.var_vcodec.set("h264")
            self.seg_vcodec.set("H.264")
            self.var_max_size.set("1600")
            self.seg_max_size.set("1600")
            self.var_bitrate.set(16)
            self.var_fps.set("60")
            self.seg_fps.set("60")
            self.var_iframe.set("0")
            self.seg_iframe.set("0")
            self.var_audio_dup.set(False)
            self.var_headless.set(True)
            self._log("Optimization mode: ultra-light 3D (1600px capture -> 1080p upscale).")

    def _update_preset_hint(self, p: Dict) -> None:
        ms = int(p.get("max_size", 0) or 0)
        res_txt = "Native" if ms == 0 else (f"720p ({ms}px)" if ms == 1280 else f"1080p ({ms}px)" if ms == 1920 else f"{ms}px")
        fps = p.get("max_fps", 60)
        br = p.get("video_bitrate_mbps", 16)
        bmode = int(p.get("bitrate_mode", 0) or 0)
        mode_txt = " · CBR" if bmode == 2 else (" · VBR" if bmode == 1 else "")
        cloud_txt = " · Google Drive" if p.get("gdrive_auto_move") else " · Saves to PC"
        self.var_preset_hint.set(f"{res_txt} · {fps}fps · {br} Mbps{mode_txt}{cloud_txt}")

    def _load_selected_preset(self) -> None:
        key = self.var_preset.get()
        p = self.presets_data.get("presets", {}).get(key)
        if not p:
            return
        self.var_preset_label.set(str(p.get("label") or key))
        self._update_preset_hint(p)

        ms = str(p.get("max_size", 0))
        self.var_max_size.set(ms)
        if ms in SIZE_VAL_TO_UI:
            self.seg_max_size.set(SIZE_VAL_TO_UI[ms])

        fps = str(p.get("max_fps", 60))
        self.var_fps.set(fps)
        if fps in ("30", "60", "90", "120"):
            self.seg_fps.set(fps)

        self.var_bitrate.set(int(p.get("video_bitrate_mbps", 16)))

        vc = p.get("video_codec", "h264")
        self.var_vcodec.set(vc)
        if vc in VCODEC_VAL_TO_UI:
            self.seg_vcodec.set(VCODEC_VAL_TO_UI[vc])

        if p.get("video_encoder"):
            self.var_video_encoder.set(p.get("video_encoder", ""))
        bmode = int(p.get("bitrate_mode", 0) or 0)
        self.var_bitrate_mode_label.set(BITRATE_MODE_LABELS.get(bmode, BITRATE_MODE_LABELS[0]))

        kf = str(p.get("i_frame_interval", 0))
        self.var_iframe.set(kf)
        if kf in ("0", "1", "2", "5"):
            self.seg_iframe.set(kf)

        ori = p.get("capture_orientation", "@270")
        self.var_orient.set(ori)
        if ori in ORIENT_VAL_TO_UI:
            self.seg_orient.set(ORIENT_VAL_TO_UI[ori])

        opt_key = p.get("optimization_mode", "off")
        self.var_opt_label.set(OPT_LABELS.get(opt_key, OPT_LABELS["off"]))
        self.var_low_lag_record_only.set(bool(p.get("low_lag_record_only", False)))
        self.var_upscale_720p.set(bool(p.get("upscale_720p_to_1080p", False)))

        cont = p.get("container", "mkv")
        self.var_container.set(cont)
        if cont in CONTAINER_VAL_TO_UI:
            self.seg_container.set(CONTAINER_VAL_TO_UI[cont])

        self.var_remux.set(bool(p.get("auto_remux_mp4", True)))
        self.var_auto_reconnect.set(bool(p.get("auto_reconnect", True)))
        self.var_audio.set(bool(p.get("record_audio", True)))
        self.var_audio_dup.set(bool(p.get("audio_dup", False)))

        ac = p.get("audio_codec", "auto")
        self.var_acodec.set(ac)
        if ac in ACODEC_VAL_TO_UI:
            self.seg_acodec.set(ACODEC_VAL_TO_UI[ac])

        ab = str(p.get("audio_bitrate_kbps", 192))
        self.var_abitrate.set(ab)
        if ab in ("128", "192", "256", "320"):
            self.seg_abitrate.set(ab)

        self.var_record_mic.set(bool(p.get("record_mic", False)))
        self.var_mic_device.set(p.get("mic_device", ""))
        mm = p.get("mic_mode", "mix")
        self.var_mic_mode_label.set(MIC_MODE_LABELS.get(mm, MIC_MODE_LABELS["mix"]))
        self.seg_mic_mode.set(MIC_TRACK_KEY_TO_UI.get(mm, "Mix 1 track"))

        self.var_replay_only.set(bool(p.get("replay_buffer_only", False)))
        self.var_headless.set(bool(p.get("headless", True)))
        self.var_screen_off.set(bool(p.get("turn_screen_off", False)))
        self.var_stay_awake.set(bool(p.get("stay_awake", True)))
        if p.get("gdrive_auto_move"):
            self.var_gdrive_move.set(True)
        self.var_gdrive_remote.set(p.get("gdrive_remote", "gdrive:Kurayami"))
        self._paint_preset_buttons()

    def _effective_connection_mode(self) -> str:
        serial = self._selected_serial()
        if serial and ":" in serial:
            return self.connection_mode if self.connection_mode in ("router", "hotspot") else "router"
        return "usb"

    def _build_config(self) -> RecordingConfig:
        opt_key = OPT_LABEL_TO_KEY.get(self.var_opt_label.get(), "off")
        mic_mode = MIC_MODE_LABEL_TO_KEY.get(self.var_mic_mode_label.get(), "mix")
        bmode = BITRATE_MODE_LABEL_TO_KEY.get(self.var_bitrate_mode_label.get(), 0)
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
            connection_mode=self._effective_connection_mode(),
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
            gdrive_remote=self.var_gdrive_remote.get().strip() or "gdrive:Kurayami",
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
                text += "  | ffmpeg 720p->1080p"
            elif cfg.optimization_mode == "ultra_light_upscale":
                text += "  | ffmpeg 1080p upscale"
            if cfg.gdrive_auto_move:
                text += f"  | rclone move -> {cfg.gdrive_remote}"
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
            self.var_status.set("scrcpy missing · open Setup Guide")
        elif not self.devices:
            self.var_status.set("Connect phone or click Wireless")
        elif not any(d.state == "device" for d in self.devices):
            self.var_status.set("Tap Allow on your phone")
        else:
            self.var_status.set("Ready · F9 to record")

    def refresh_devices(self, prefer_serial: str = "") -> None:
        devices, err = list_adb_devices()
        self.devices = devices
        self._update_queue_button_label()
        if err:
            self._set_connection_badge("missing")
            self.cmb_device.configure(values=["scrcpy / adb missing"])
            self.var_device.set("scrcpy / adb missing")
            self._update_idle_status_guide(err)
            self._log(err)
            return

        if not devices:
            self._set_connection_badge("none")
            self.cmb_device.configure(values=["No phone detected"])
            self.var_device.set("No phone detected")
            self._update_idle_status_guide(None)
            return

        labels = [d.display_name for d in devices]
        self.cmb_device.configure(values=labels)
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
        self._rebuild_preset_grid()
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
            messagebox.showerror("scrcpy Not Found", f"Extract scrcpy-win64 into:\n{BASE_DIR / 'scrcpy'}")
            return

        try:
            cfg = self._build_config()
        except Exception as exc:
            messagebox.showerror("Invalid Settings", str(exc))
            return

        if cfg.record_mic and not cfg.mic_device:
            messagebox.showwarning("Select Mic", "Click Scan Mics and select a laptop mic first (or turn Laptop microphone off).")
            return

        out_path = make_output_path(Path(self.var_out_dir.get()), cfg.container, mode=cfg.connection_mode)
        self.session = RecordingSession(
            config=cfg,
            output_path=out_path,
            scrcpy_bin=scrcpy_bin,
            on_log=lambda line: self.after(0, self._log, line),
            on_exit=lambda rc, raw_p, mp4_p, moved: self.after(0, self._on_recording_finished, rc, raw_p, mp4_p, moved),
            on_status=lambda state: self.after(0, self._set_connection_badge, state),
        )
        self.session.start()
        if self.var_hotkeys_beep.get():
            play_beep("start")
        self._is_recording_ui = True
        self._paint_rec_tally()
        self.btn_record.configure(state="normal", text="Stop Recording  ·  F9")
        self.btn_highlight.configure(state="normal")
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
                self.var_status.set(f"Reconnecting (pt {self.session.part_number}) · {mb:.1f} MB")
            elif self.session.part_number > 1:
                self.var_status.set(f"Rec pt {self.session.part_number} · {mm:02d}:{ss:02d} · {mb:.1f} MB")
            else:
                self.var_status.set(f"Rec · {mm:02d}:{ss:02d} · {mb:.1f} MB")
            self.after(500, self._tick_timer)

    def _on_recording_finished(self, rc: int, raw_path: Path, mp4_path: Optional[Path], moved_to_cloud: bool) -> None:
        self._is_recording_ui = False
        self._paint_rec_tally()
        self.btn_record.configure(state="normal", text="Start Recording  ·  F9")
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
            self.var_status.set(f"Queued for Drive: {final_file.name}")
            return
        if self.session and self.session.config.replay_buffer_only:
            cnt = len(self.session.saved_highlights)
            self.var_status.set(f"Replay buffer stopped · {cnt} highlight(s)")
            return
        final_file = mp4_path or raw_path
        if final_file.is_file() and final_file.stat().st_size > 0:
            self.last_recorded_file = final_file
            mb = final_file.stat().st_size / (1024 * 1024)
            tag = "Dropped · saved" if (self.session and self.session.connection_state == "dropped") else "Saved"
            audio_tag = ""
            if self.session and self.session.config.record_audio:
                if self.session.last_has_audio is True:
                    audio_tag = " · Audio OK"
                elif self.session.last_has_audio is False:
                    audio_tag = " · No audio"
            self.var_status.set(f"{tag}: {final_file.name} ({mb:.1f} MB){audio_tag}")
        else:
            self.var_status.set(f"Stopped (code {rc}) · open Log")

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
        wave_color = self._c("waveform")

        def _worker() -> None:
            png, _ = extract_waveform_png(path, width=w, height=48, out_png=self._ed_wave_png, color=wave_color)
            self._safe_after(0, self._ed_apply_waveform, png)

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
        self._ed_track_widgets.clear()
        if not self.ed_streams:
            ctk.CTkLabel(self.tracks_frame, text="No stream details found.", font=self._ctk_font(11), text_color=C["text_muted"]).pack(anchor="w", padx=8, pady=8)
            return
        for st in self.ed_streams:
            var = tk.BooleanVar(value=True)
            self.ed_stream_vars.append((st.map_spec, var))
            row = ctk.CTkFrame(self.tracks_frame, fg_color="transparent")
            row.pack(fill="x", padx=6, pady=4)
            col = ctk.CTkFrame(row, fg_color="transparent")
            col.pack(side="left", fill="x", expand=True, padx=(0, 6))
            ctk.CTkLabel(col, text=f"[{st.map_spec}] {st.stream_type} ({st.codec})", font=self._ctk_font(11, "semibold"), text_color=C["text_primary"], anchor="w").pack(fill="x")
            if st.summary:
                ctk.CTkLabel(col, text=st.summary, font=self._ctk_font(10, "mono"), text_color=C["text_muted"], anchor="w", wraplength=210, justify="left").pack(fill="x")
            sw = self._color_switch(row, variable=var)
            sw.pack(side="right")
            self._ed_track_widgets.append(sw)

    def _ed_refresh_segments_ui(self) -> None:
        self.lst_segments.delete(0, "end")
        for idx, (s, e) in enumerate(self.ed_segments, start=1):
            dur = max(0.0, e - s)
            marker = ">" if (idx - 1) == self.ed_active_seg_idx else " "
            self.lst_segments.insert("end", f"{marker} {idx:02d}  {format_timestamp(s)} - {format_timestamp(e)} ({dur:.1f}s)")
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

    def _ed_update_mode_badge(self) -> None:
        if not hasattr(self, "lbl_mode_dot"):
            return
        if not self.ed_extra_clips:
            self.var_ed_mode_badge.set("Lossless instant copy · 0% quality loss")
            self.lbl_mode_dot.configure(text_color=C["positive"])
        else:
            self.var_ed_mode_badge.set(f"Multi-clip concat ({len(self.ed_extra_clips) + 1} clips)")
            self.lbl_mode_dot.configure(text_color=C["warning"])

    def _ed_timeline_drag(self, event: tk.Event) -> None:
        if self.ed_duration <= 0:
            return
        w = max(1, self.ed_timeline.winfo_width())
        self.ed_playhead = max(0.0, min(1.0, event.x / float(w))) * self.ed_duration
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
        w = max(10, c.winfo_width() if c.winfo_width() > 20 else 480)
        h = max(10, c.winfo_height() if c.winfo_height() > 20 else 52)
        c.create_rectangle(0, 0, w, h, fill=self._c("recessed"), outline="")
        if self.ed_duration > 0:
            for idx, (s, e) in enumerate(self.ed_segments):
                x1 = int((s / self.ed_duration) * w)
                x2 = max(x1 + 3, int((e / self.ed_duration) * w))
                c.create_rectangle(
                    x1, 3, x2, h - 3,
                    fill=self._c("seg_active_fill") if idx == self.ed_active_seg_idx else self._c("seg_inactive_fill"),
                    stipple="gray25", outline="",
                )
        if self._ed_wave_photo is not None:
            c.create_image(w // 2, h // 2, image=self._ed_wave_photo, anchor="center")
        if self.ed_duration <= 0:
            return
        for idx, (s, e) in enumerate(self.ed_segments):
            x1 = int((s / self.ed_duration) * w)
            x2 = max(x1 + 3, int((e / self.ed_duration) * w))
            active = idx == self.ed_active_seg_idx
            c.create_rectangle(
                x1, 3, x2, h - 3, fill="",
                outline=self._c("seg_active_border") if active else self._c("seg_inactive_border"),
                width=2 if active else 1,
            )
            if x2 - x1 > 28:
                tag = f"#{idx + 1}"
                tw = max(22, len(tag) * 7 + 8)
                c.create_rectangle(
                    x1 + 5, 6, x1 + 5 + tw, 20,
                    fill=self._c("seg_tag_bg") if active else self._c("seg_inact_tag_bg"),
                    outline="",
                )
                c.create_text(
                    x1 + 5 + tw // 2, 13, text=tag,
                    fill=self._c("seg_tag_fg") if active else self._c("seg_inact_tag_fg"),
                    font=self._tk_font(8, "mono"),
                )
        px = int((self.ed_playhead / self.ed_duration) * w)
        c.create_line(px, 0, px, h, fill=self._c("playhead"), width=2)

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
            png_path, err = extract_preview_frame_png(video_path=inp, timestamp_sec=ts, max_width=480, max_height=270, out_png=self._ed_preview_png)
            self._safe_after(0, self._ed_apply_preview_frame, seq, png_path, err)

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
        png, err = extract_preview_frame_png(video_path=inp, timestamp_sec=self.ed_playhead, max_width=0, max_height=0, out_png=out_png)
        if png:
            msg = f"Saved snapshot: snapshots/{png.name}"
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
            s_str, e_str = format_timestamp(seg[0]), format_timestamp(seg[1])
        cmd = build_ffplay_preview_command(input_path=inp, trim_start=s_str, trim_end=e_str, ffplay_bin=ffplay_bin)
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
        self.btn_ed_export.configure(state="normal", text="Export Lossless")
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
        remote = self.var_gdrive_remote.get().strip() or "gdrive:Kurayami"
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
    app = KurayamiApp()
    app.mainloop()
