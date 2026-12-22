@echo off
title JobertRec — Create Desktop Shortcut
cd /d "%~dp0"
python -c "from pathlib import Path; from recorder_core import create_desktop_shortcut; ok, msg = create_desktop_shortcut(Path.cwd(), 'JobertRec'); print(msg)"
pause
