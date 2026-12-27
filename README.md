<p align="left">
  <img src="assets/kurayami.png" alt="Kurayami Icon" width="72" />
</p>

# Kurayami — Easy Android Screen & Audio Recorder for Windows

Record your Android phone screen **and internal game audio** straight to your Windows PC over USB or Wi-Fi—with zero bloat, crash-safe `.mkv` recording, and a built-in Lossless Trimmer.

---

## 1-Click Download & Setup (No Python Needed!)

1. Go to [**Releases → Latest**](https://github.com/axlbroo16-sudo/Kurayami/releases/latest) and download **`Kurayami-Windows-vX.Y.Z.zip`**.
2. Extract the ZIP anywhere (e.g. `Desktop\Kurayami`).
3. Double-click **`Install_and_Setup.bat`** once:
   - Detects the bundled **`Kurayami.exe`** (zero Python required!) and bundled **`scrcpy` + `adb`**.
   - Checks / offers to install **FFmpeg** (for MP4 conversion, lossless trimming & optional 1080p upscale).
   - Creates a **Kurayami Desktop Shortcut**.
   - *(Optional)* Links **Google Drive** via `rclone`.
4. Launch **Kurayami** from your Desktop shortcut (or `Kurayami.exe`) and record!

<details>
<summary>Run from source instead (developers)</summary>

1. Clone this repo or click **Code → Download ZIP**.
2. Double-click **`Install_and_Setup.bat`** (auto-checks Python 3, installs `customtkinter`, downloads `scrcpy` + `adb`, offers FFmpeg, and creates a Desktop shortcut).
3. Run `Launch_GUI.bat`.

</details>

---

## Phone Setup (One-Time, 30 Seconds)

1. On your Android phone, go to **Settings → About phone → Software information**.
2. Tap **Build number** **7 times** to unlock Developer Options.
3. Go to **Settings → Developer options** and turn ON **USB debugging**.
4. Plug your phone into your PC via USB and tap **Allow** on the prompt.

---

## Key Features

- **Automatic Wireless Connect (No IP Needed)** — one unified **`Wireless / Connect ▾`** button automatically detects your phone via USB setup, last-known IP, mDNS Wireless Debugging, 5 GHz Hotspot gateway, or quick subnet scan.
- **Automatic Game Sound (`auto` Audio Codec)** — captures with `opus` (reliable on Android 13–16 / Samsung One UI) and automatically converts audio to `AAC 192k` during `.mkv → .mp4` remux with **zero video re-encoding** (`-c:v copy`).
- **Crash-Safe `.mkv` Recording** — bumped USB cables or Wi-Fi drops never corrupt your recording; finished clips auto-remux cleanly to `.mp4` (`-map 0 -c copy`).
- **Tuned Landscape Presets**
  - **High Quality (USB / Strong 5 GHz):** `1080p · 60fps · 16 Mbps VBR`
  - **Cool / Wireless (CBR):** `720p · 60fps · 8 Mbps CBR` (reduces phone heat & Wi-Fi spikes)
  - **Low-Lag Mode (Record Only):** `--no-playback --no-control --video-buffer=0`
- **Hardware Encoder Selector (under Advanced)** — runs `scrcpy --list-encoders` once and locks onto your phone's hardware H.264 encoder (e.g. `c2.mtk.avc.encoder`).
- **Thermal Warning HUD** — monitors battery temperature *only while recording* (zero idle polling) and suggests switching to the Cool preset if the phone gets warm.
- **Local Google Drive Queue** — offline hotspot captures or failed Drive uploads are queued safely in `gdrive_queue.json` and flushed when you're back online.
- **Clean Auto-Naming** — `YYYY-MM-DD_HH-MM-SS_<mode>.mp4` (`_usb`, `_router`, `_hotspot`).
- **Built-in Lossless Trimmer** — waveform timeline, `I` / `O` / `S` cuts, instant `-c copy` export, track toggles, snapshots, and multi-clip concat.

---

## Hotkeys & Launchers

| Shortcut / File | Action |
|---|---|
| `F9` | Start / Stop Recording (with confirmation beep) |
| `F10` | Save instant Highlight clip (last 15/30/60/90s) |
| `Launch_GUI.bat` | Open the desktop app |
| `Install_and_Setup.bat` | 1-click installer & setup |
| `Record_Menu.bat` | Zero-bloat CLI preset menu |
| `Setup_GDrive.bat` | Optional one-time Google Drive link |
| `Build_EXE.bat` | Optional standalone `Kurayami.exe` builder |

---

## Troubleshooting

- **No audio in recording:** Make sure **Record Game Sound** is checked, keep **Audio Codec** on `auto`, turn your phone's media volume up, and play game/media audio before recording. Kurayami displays **`· Audio OK`** or **`· NO AUDIO!`** on the status bar when each clip finishes.
- **Wireless won't connect:** Plug in USB once, click **`Wireless / Connect ▾` → Auto Connect Wireless (No IP Needed)**, and unplug once the badge turns green.
- **Phone gets warm on long sessions:** Switch to the **Cool / Wireless (`-m 1280`)** preset.

---

## License

Free for personal use. Built on top of [scrcpy](https://github.com/Genymobile/scrcpy), [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter), [FFmpeg](https://ffmpeg.org/), and optional [rclone](https://rclone.org/).
