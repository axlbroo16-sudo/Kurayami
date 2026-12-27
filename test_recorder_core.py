"""Automated unit & real-FFmpeg integration tests for KurayamiRec v3.3 (Monochrome Studio Console)."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from recorder_core import (
    GDRIVE_QUEUE_FILENAME,
    RecordingConfig,
    build_ffplay_preview_command,
    build_highlight_ffmpeg_command,
    build_mic_merge_command,
    build_replay_segment_command,
    build_scrcpy_command,
    config_from_preset,
    enqueue_gdrive_file,
    export_cut_segments,
    extract_preview_frame_png,
    extract_waveform_png,
    find_asset,
    find_binary,
    flush_gdrive_queue,
    format_timestamp,
    load_gdrive_queue,
    load_presets,
    make_output_path,
    parse_adb_devices_output,
    parse_battery_dumpsys,
    parse_default_gateways_from_ipconfig,
    parse_dshow_audio_devices,
    parse_mdns_adb_targets,
    parse_scrcpy_encoders,
    parse_timestamp,
    parse_wifi_ip_from_adb,
    pick_best_hw_encoder,
    probe_media_details,
    remux_mkv_to_mp4,
    run_quick_edit,
    upscale_720p_to_1080p_landscape,
)


class TestKurayamiRecV33(unittest.TestCase):
    def test_low_lag_gaming_optimization_mode(self):
        cfg = RecordingConfig(
            max_size=0,
            max_fps=60,
            video_bitrate_mbps=16,
            video_codec="h265",
            capture_orientation="@270",
            optimization_mode="low_lag_gaming",
            record_audio=True,
            audio_dup=True,
            headless=True,
            device_serial="R94Y30EJ3EZ",
        )
        cmd = build_scrcpy_command(cfg, Path("out.mkv"), scrcpy_bin="scrcpy.exe")
        self.assertIn("--video-codec=h264", cmd)
        self.assertIn("--video-codec-options=priority=0", cmd)
        self.assertIn("--audio-source=playback", cmd)
        self.assertIn("--audio-dup", cmd)
        self.assertIn("--no-window", cmd)
        self.assertNotIn("--no-playback", cmd)

    def test_ultra_light_upscale_mode_caps_size_to_1600(self):
        cfg = RecordingConfig(
            max_size=0,
            optimization_mode="ultra_light_upscale",
            record_audio=True,
            headless=True,
        )
        cmd = build_scrcpy_command(cfg, Path("out.mkv"))
        self.assertIn("--max-size=1600", cmd)
        self.assertIn("--video-codec-options=priority=0", cmd)

    def test_wifi_ip_parser_route_and_wlan0(self):
        route_out = "192.168.1.0/24 dev wlan0 proto kernel scope link src 192.168.1.42\n"
        self.assertEqual(parse_wifi_ip_from_adb(route_out), "192.168.1.42")
        wlan_out = "inet 10.0.0.15/24 brd 10.0.0.255 scope global wlan0\n"
        self.assertEqual(parse_wifi_ip_from_adb(wlan_out), "10.0.0.15")

    def test_adb_wifi_device_display(self):
        sample = "List of devices attached\n192.168.1.42:5555\tdevice model:SM_A166P\n"
        devs = parse_adb_devices_output(sample)
        self.assertEqual(len(devs), 1)
        self.assertTrue(devs[0].is_wifi)
        self.assertIn("Wi-Fi", devs[0].display_name)

    def test_battery_dumpsys_parser(self):
        sample = "Current Battery Service state:\n  level: 84\n  temperature: 375\n"
        level, temp_c = parse_battery_dumpsys(sample)
        self.assertEqual(level, 84)
        self.assertEqual(temp_c, 37.5)

    def test_dshow_audio_devices_parser(self):
        modern = (
            '[dshow @ 000001] "Integrated Webcam" (video)\n'
            '[dshow @ 000001] "Microphone Array (Realtek(R) Audio)" (audio)\n'
        )
        self.assertEqual(parse_dshow_audio_devices(modern), ["Microphone Array (Realtek(R) Audio)"])

    def test_highlight_and_mic_merge_commands(self):
        hl = build_highlight_ffmpeg_command(Path("live.mkv"), 30, Path("hl.mp4"), ffmpeg_bin="ffmpeg")
        self.assertIn("-sseof", hl)
        self.assertIn("-30", hl)

        cmd_mix = build_mic_merge_command(Path("v.mp4"), Path("m.m4a"), Path("out.mp4"), mic_mode="mix")
        self.assertTrue(any("amix=inputs=2" in token for token in cmd_mix))

        cmd_sep = build_mic_merge_command(Path("v.mp4"), Path("m.m4a"), Path("out.mp4"), mic_mode="separate_tracks")
        self.assertIn("1:a:0", cmd_sep)

    def test_timestamp_helpers_and_ffplay_preview_cmd(self):
        self.assertEqual(format_timestamp(65.5), "00:01:05.50")
        self.assertAlmostEqual(parse_timestamp("00:01:05.50") or 0.0, 65.5, places=2)
        cmd = build_ffplay_preview_command(
            Path("clip.mp4"),
            trim_start="00:00:02.00",
            trim_end="00:00:10.00",
            rotate="90_cw",
            crop_aspect="9:16",
            brightness=0.1,
            contrast=1.2,
            saturation=1.3,
        )
        self.assertIn("-ss", cmd)
        self.assertIn("-t", cmd)
        self.assertIn("8.00", cmd)
        self.assertIn("-vf", cmd)

    def test_real_ffmpeg_losslesscut_waveform_streams_and_multisegment(self):
        ffmpeg_bin = find_binary("ffmpeg")
        if not ffmpeg_bin:
            self.skipTest("ffmpeg not available")

        with tempfile.TemporaryDirectory() as tmp:
            td = Path(tmp)
            clip1 = td / "clip1.mp4"
            clip2 = td / "clip2.mp4"

            for idx, target in enumerate((clip1, clip2), start=1):
                subprocess.run(
                    [
                        ffmpeg_bin,
                        "-y",
                        "-f",
                        "lavfi",
                        "-i",
                        "testsrc=duration=3.0:size=320x180:rate=24",
                        "-f",
                        "lavfi",
                        "-i",
                        f"sine=frequency={440 * idx}:duration=3.0",
                        "-c:v",
                        "libx264",
                        "-pix_fmt",
                        "yuv420p",
                        "-c:a",
                        "aac",
                        "-shortest",
                        str(target),
                    ],
                    capture_output=True,
                    check=True,
                )

            # 1. Probe streams (LosslessCut Tracks panel)
            dur, streams = probe_media_details(clip1, ffmpeg_bin)
            self.assertIsNotNone(dur)
            self.assertGreaterEqual(len(streams), 2)
            self.assertTrue(any(s.stream_type == "Video" for s in streams))
            self.assertTrue(any(s.stream_type == "Audio" for s in streams))

            # 2. Waveform PNG generation (default backward-compatible, custom monochrome color, invalid fallback)
            wave_png = td / "wave.png"
            wp, werr = extract_waveform_png(clip1, width=480, height=54, out_png=wave_png, ffmpeg_bin=ffmpeg_bin)
            self.assertIsNone(werr)
            self.assertTrue(wp is not None and wave_png.is_file() and wave_png.stat().st_size > 100)
            self.assertTrue(wave_png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

            wave_custom_png = td / "wave_custom.png"
            wp2, werr2 = extract_waveform_png(
                clip1, width=480, height=54, out_png=wave_custom_png, ffmpeg_bin=ffmpeg_bin, color="#a1a1aa"
            )
            self.assertIsNone(werr2)
            self.assertTrue(wp2 is not None and wave_custom_png.is_file() and wave_custom_png.stat().st_size > 100)
            self.assertTrue(wave_custom_png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

            wave_fallback_png = td / "wave_fallback.png"
            wp3, werr3 = extract_waveform_png(
                clip1, width=480, height=54, out_png=wave_fallback_png, ffmpeg_bin=ffmpeg_bin, color=";bad"
            )
            self.assertIsNone(werr3)
            self.assertTrue(wp3 is not None and wave_fallback_png.is_file() and wave_fallback_png.stat().st_size > 100)
            self.assertTrue(wave_fallback_png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

            # 3. Preview frame PNG extraction
            prev_png = td / "prev.png"
            pp, perr = extract_preview_frame_png(
                clip1, timestamp_sec=1.0, crop_aspect="9:16", rotate="90_cw", out_png=prev_png, ffmpeg_bin=ffmpeg_bin
            )
            self.assertIsNone(perr)
            self.assertTrue(pp is not None and prev_png.stat().st_size > 100)

            # 4. Lossless multi-segment cut & merge
            merged_lossless = td / "lossless_merged.mp4"
            files, msg = export_cut_segments(
                input_path=clip1,
                output_path=merged_lossless,
                segments=[(0.0, 1.0), (1.8, 2.8)],
                merge_segments=True,
                selected_maps=[s.map_spec for s in streams],
                ffmpeg_bin=ffmpeg_bin,
            )
            self.assertEqual(len(files), 1, msg)
            self.assertTrue(merged_lossless.is_file() and merged_lossless.stat().st_size > 1000)

            # 5. Separate segment lossless export
            sep_base = td / "sep_out.mp4"
            sep_files, smsg = export_cut_segments(
                input_path=clip1,
                output_path=sep_base,
                segments=[(0.0, 0.9), (1.5, 2.4)],
                merge_segments=False,
                ffmpeg_bin=ffmpeg_bin,
            )
            self.assertEqual(len(sep_files), 2, smsg)

            # 6. Smart re-encode with 9:16 crop + extra clip append
            fx_out = td / "fx_merged.mp4"
            res_p, fx_msg = run_quick_edit(
                input_path=clip1,
                output_path=fx_out,
                trim_start="00:00:00.20",
                trim_end="00:00:01.20",
                crop_aspect="9:16",
                color_tone="vibrant",
                extra_clips=[clip2],
                ffmpeg_bin=ffmpeg_bin,
            )
            self.assertIsNotNone(res_p, fx_msg)
            self.assertTrue(fx_out.is_file() and fx_out.stat().st_size > 1000)

    def test_all_presets_valid(self):
        data = load_presets()
        for key, p in data["presets"].items():
            cfg = config_from_preset(p)
            cmd = build_scrcpy_command(cfg, Path(f"{key}.{cfg.container}"))
            self.assertIn(f"--record={key}.{cfg.container}", cmd)

    def test_cli_dry_run_low_lag(self):
        cli_path = Path(__file__).resolve().parent / "cli_launcher.py"
        proc = subprocess.run(
            [sys.executable, str(cli_path), "--preset", "landscape_low_lag", "--dry-run"],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("--video-codec-options=priority=0", proc.stdout)
        self.assertIn("--audio-codec=opus", proc.stdout)


    def test_gdrive_status_url_and_pending_upload(self):
        import stat
        import tempfile
        from recorder_core import (
            check_gdrive_status,
            get_gdrive_folder_url,
            move_to_gdrive,
            upload_pending_recordings,
        )

        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            import os
            if os.name == "nt":
                fake_rclone = td_path / "fake_rclone.cmd"
                script_lines = [
                    "@echo off",
                    'if "%~1"=="listremotes" (echo gdrive:& exit /b 0)',
                    'if "%~1"=="mkdir" (exit /b 0)',
                    'if "%~1"=="lsjson" (echo {"ID":"1AbCDefGhIjKlMnOpQrStUvWxYz"}& exit /b 0)',
                    'if "%~1"=="move" (del /f /q "%~2" >nul 2>&1 & exit /b 0)',
                    "exit /b 0",
                ]
                fake_rclone.write_text("\r\n".join(script_lines) + "\r\n", encoding="utf-8")
            else:
                fake_rclone = td_path / "fake_rclone.sh"
                script_lines = [
                    "#!/bin/sh",
                    'case "$1" in',
                    "  listremotes) echo 'gdrive:' ;;",
                    "  mkdir) exit 0 ;;",
                    """  lsjson) echo '{"ID":"1AbCDefGhIjKlMnOpQrStUvWxYz"}' ;;""",
                    '  move) rm -f "$2"; exit 0 ;;',
                    "  *) exit 0 ;;",
                    "esac",
                ]
                fake_rclone.write_text("\n".join(script_lines) + "\n", encoding="utf-8")
                fake_rclone.chmod(fake_rclone.stat().st_mode | stat.S_IEXEC)

            ok, msg = check_gdrive_status("gdrive:KurayamiRec", rclone_bin=str(fake_rclone))
            self.assertTrue(ok, msg)
            self.assertIn("gdrive:", msg)

            ok_url, url = get_gdrive_folder_url("gdrive:KurayamiRec", rclone_bin=str(fake_rclone))
            self.assertTrue(ok_url)
            self.assertEqual(url, "https://drive.google.com/drive/folders/1AbCDefGhIjKlMnOpQrStUvWxYz")

            clip1 = td_path / "clip1.mp4"
            clip1.write_bytes(b"fake-mp4-data")
            ok_move, move_msg = move_to_gdrive(clip1, "gdrive:KurayamiRec", rclone_bin=str(fake_rclone))
            self.assertTrue(ok_move, move_msg)
            self.assertFalse(clip1.exists())
            self.assertIn("https://drive.google.com/drive/folders/1AbCDefGhIjKlMnOpQrStUvWxYz", move_msg)

            rec_dir = td_path / "recordings"
            rec_dir.mkdir()
            (rec_dir / "a.mp4").write_bytes(b"1234")
            (rec_dir / "b.mkv").write_bytes(b"5678")
            ok_up, up_msg = upload_pending_recordings(rec_dir, "gdrive:KurayamiRec", rclone_bin=str(fake_rclone))
            self.assertTrue(ok_up, up_msg)
            self.assertIn("Uploaded all 2 clip(s)", up_msg)
            self.assertIn("https://drive.google.com/drive/folders/1AbCDefGhIjKlMnOpQrStUvWxYz", up_msg)

            # Test local queue + flush
            q_file = td_path / GDRIVE_QUEUE_FILENAME
            c_q = td_path / "queued.mp4"
            c_q.write_bytes(b"queued-clip")
            self.assertEqual(enqueue_gdrive_file(q_file, c_q, "gdrive:KurayamiRec", reason="offline hotspot"), 1)
            self.assertEqual(len(load_gdrive_queue(q_file)), 1)
            up_q, rem_q, q_msg = flush_gdrive_queue(q_file, rclone_bin=str(fake_rclone))
            self.assertEqual(up_q, 1, q_msg)
            self.assertEqual(rem_q, 0, q_msg)
            self.assertFalse(c_q.exists())

    def test_bundled_kurayamirec_icons_exist(self):
        for rel in ("assets/kurayamirec.ico", "assets/kurayamirec.png", "assets/kurayamirec_24.png"):
            p = find_asset(rel)
            self.assertIsNotNone(p, f"Missing icon asset: {rel}")
            assert p is not None
            self.assertGreater(p.stat().st_size, 0, f"Empty icon asset: {rel}")

    def test_tuned_landscape_presets_and_low_lag_record_only(self):
        data = load_presets()
        hq = config_from_preset(data["presets"]["landscape_hq_usb"])
        cmd_hq = build_scrcpy_command(hq, Path("out.mkv"))
        self.assertIn("--max-size=1920", cmd_hq)
        self.assertIn("--max-fps=60", cmd_hq)
        self.assertIn("--video-bit-rate=16M", cmd_hq)
        self.assertIn("--video-codec-options=i-frame-interval=1,bitrate-mode=1", cmd_hq)
        self.assertIn("--audio-codec=opus", cmd_hq)  # auto -> opus capture (remuxed to AAC on MP4)

        cool = config_from_preset(data["presets"]["landscape_cool_wireless"])
        cool.low_lag_record_only = True
        cool.video_encoder = "c2.mtk.avc.encoder"
        cmd_cool = build_scrcpy_command(cool, Path("out.mkv"))
        self.assertIn("--max-size=1280", cmd_cool)
        self.assertIn("--max-fps=60", cmd_cool)
        self.assertIn("--video-bit-rate=8M", cmd_cool)
        self.assertIn("--video-codec-options=i-frame-interval=1,bitrate-mode=2", cmd_cool)
        self.assertIn("--video-encoder=c2.mtk.avc.encoder", cmd_cool)
        self.assertIn("--no-playback", cmd_cool)
        self.assertIn("--no-control", cmd_cool)
        self.assertIn("--video-buffer=0", cmd_cool)

    def test_ipconfig_gateway_parser_and_wifi_priority(self):
        sample = (
            "Ethernet adapter Ethernet:\r\n"
            "   Default Gateway . . . . . . . . . : 10.0.0.1\r\n"
            "\r\n"
            "Wireless LAN adapter Wi-Fi:\r\n"
            "   IPv4 Address. . . . . . . . . . . : 192.168.43.5\r\n"
            "   Default Gateway . . . . . . . . . : fe80::1%13\r\n"
            "                                       192.168.43.1\r\n"
        )
        gws = parse_default_gateways_from_ipconfig(sample)
        self.assertEqual(gws, ["192.168.43.1", "10.0.0.1"])

    def test_mdns_adb_parser(self):
        sample = (
            "List of discovered mdns services\n"
            "adb-R94Y30EJ3EZ-abc123\t_adb-tls-connect._tcp.\t192.168.1.5:41234\n"
            "adb-local\t_adb._tcp.\t127.0.0.1:5555\n"
        )
        self.assertEqual(parse_mdns_adb_targets(sample), ["192.168.1.5:41234"])

    def test_scrcpy_encoder_parser_prefers_hw_vendor(self):
        sample = (
            "[server] List of video encoders:\n"
            "    --video-codec=h264 --video-encoder=c2.mtk.avc.encoder             (hw) [vendor]\n"
            "    --video-codec=h264 --video-encoder=c2.android.avc.encoder         (sw)\n"
            "    --video-codec=h264 --video-encoder=OMX.MTK.VIDEO.ENCODER.AVC      (hw) [vendor] (alias for c2.mtk.avc.encoder)\n"
            "    --video-codec=h265 --video-encoder=c2.mtk.hevc.encoder            (hw) [vendor]\n"
        )
        encs = parse_scrcpy_encoders(sample)
        self.assertEqual(len(encs), 4)
        self.assertEqual(pick_best_hw_encoder(encs, "h264"), "c2.mtk.avc.encoder")
        self.assertEqual(pick_best_hw_encoder(encs, "h265"), "c2.mtk.hevc.encoder")

    def test_auto_naming_and_replay_segment_cmd(self):
        with tempfile.TemporaryDirectory() as td:
            p = make_output_path(Path(td), "mkv", mode="hotspot")
            self.assertTrue(p.name.endswith("_hotspot.mkv"))
            self.assertRegex(p.name, r"^\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}_hotspot\.mkv$")
            cmd = build_replay_segment_command("live.mkv", Path(td) / "buf", segment_time=6, segment_wrap=12)
            self.assertIn("-segment_time", cmd)
            self.assertIn("6", cmd)
            self.assertIn("-segment_wrap", cmd)
            self.assertIn("12", cmd)

    def test_real_ffmpeg_remux_keep_on_error_and_720p_upscale(self):
        ffmpeg_bin = find_binary("ffmpeg")
        if not ffmpeg_bin:
            self.skipTest("ffmpeg not available")
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            good_mkv = td_path / "good.mkv"
            subprocess.run(
                [
                    ffmpeg_bin, "-y",
                    "-f", "lavfi", "-i", "testsrc=duration=1.0:size=1280x720:rate=24",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(good_mkv),
                ],
                capture_output=True,
                check=True,
            )
            mp4, msg = remux_mkv_to_mp4(good_mkv, ffmpeg_bin=ffmpeg_bin, delete_source_mkv=False)
            self.assertIsNotNone(mp4, msg)
            self.assertTrue(mp4.is_file() and mp4.stat().st_size > 500)

            up, umsg = upscale_720p_to_1080p_landscape(mp4, ffmpeg_bin=ffmpeg_bin, delete_source=False)
            self.assertIsNotNone(up, umsg)
            self.assertTrue(up.is_file() and up.stat().st_size > 500)

            bad_mkv = td_path / "corrupt.mkv"
            bad_mkv.write_bytes(b"not-a-valid-mkv")
            res_bad, _ = remux_mkv_to_mp4(bad_mkv, ffmpeg_bin=ffmpeg_bin, delete_source_mkv=True)
            self.assertIsNone(res_bad)
            self.assertTrue(bad_mkv.exists())  # must keep .mkv on FFmpeg error

if __name__ == "__main__":
    unittest.main()
