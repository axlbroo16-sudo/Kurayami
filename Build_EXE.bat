@echo off
title KurayamiRec - Build Standalone Windows EXE
cd /d "%~dp0"
echo Checking PyInstaller...
python -m PyInstaller --version >nul 2>nul
if %errorlevel% neq 0 (
    echo Installing PyInstaller...
    python -m pip install --upgrade pyinstaller
)
echo.
echo Building KurayamiRec.exe (windowed, no console popup)...
python -m PyInstaller --noconfirm --onefile --windowed --name KurayamiRec --icon "assets\kurayamirec.ico" --add-data "assets;assets" --distpath "%~dp0" gui_recorder.py
if exist "%~dp0KurayamiRec.exe" (
    echo.
    echo SUCCESS! Created: "%~dp0KurayamiRec.exe"
    echo Cleaning temporary build files...
    rmdir /s /q "%~dp0build" 2>nul
    del /f /q "%~dp0KurayamiRec.spec" 2>nul
    echo.
    echo You can now double-click KurayamiRec.exe directly (or zip this folder to share!).
) else (
    echo Build failed. Check errors above.
)
pause
