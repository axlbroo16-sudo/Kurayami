@echo off
title Kurayami - Build Standalone Windows EXE
cd /d "%~dp0"
echo Checking PyInstaller...
python -m PyInstaller --version >nul 2>nul
if %errorlevel% neq 0 (
    echo Installing PyInstaller...
    python -m pip install --upgrade pyinstaller
)
python -m pip install --quiet --upgrade customtkinter
echo.
echo Building Kurayami.exe (windowed, no console popup)...
python -m PyInstaller --noconfirm --onefile --windowed --name Kurayami --icon "assets\kurayami.ico" --add-data "assets;assets" --collect-all customtkinter --distpath "%~dp0" gui_recorder.py
if exist "%~dp0Kurayami.exe" (
    echo.
    echo SUCCESS! Created: "%~dp0Kurayami.exe"
    echo Cleaning temporary build files...
    rmdir /s /q "%~dp0build" 2>nul
    del /f /q "%~dp0Kurayami.spec" 2>nul
    echo.
    echo You can now double-click Kurayami.exe directly (or zip this folder to share!).
) else (
    echo Build failed. Check errors above.
)
pause
