@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw gui_recorder.py
) else (
    python gui_recorder.py
)
