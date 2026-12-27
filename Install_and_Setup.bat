@echo off
setlocal EnableDelayedExpansion
title Kurayami - 1-Click Easy Installer & Setup
cd /d "%~dp0"

echo ================================================================
echo   Kurayami - Easy Installer ^& Setup (Windows 10/11)
echo ================================================================
echo.

:: ---- Step 1: Check Standalone EXE or Python 3 ----
set "USE_EXE=0"
if exist "%~dp0Kurayami.exe" (
    set "USE_EXE=1"
    echo [1/4] Standalone Kurayami.exe detected ^(no Python needed!^)
) else (
    echo [1/4] Checking Python 3...
    where python >nul 2>nul
    if !errorlevel! neq 0 (
        echo       Python not found. Attempting automatic install via winget...
        where winget >nul 2>nul
        if !errorlevel! equ 0 (
            winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
            if !errorlevel! neq 0 (
                echo [WARN] Could not auto-install Python. Please install Python 3 from https://www.python.org/downloads/
                echo        Make sure to tick "Add Python to PATH" during installation.
                pause
                exit /b 1
            )
            echo       Python installed! Please close and re-run Install_and_Setup.bat so PATH refreshes.
            pause
            exit /b 0
        ) else (
            echo [ERROR] Python 3 is required. Download it from https://www.python.org/downloads/
            echo         Make sure to tick "Add Python to PATH" during installation.
            start "" "https://www.python.org/downloads/"
            pause
            exit /b 1
        )
    ) else (
        for /f "delims=" %%V in ('python --version 2^>^&1') do echo       OK: %%V
        python -c "import customtkinter" >nul 2>nul
        if !errorlevel! neq 0 (
            echo       Installing CustomTkinter UI library...
            python -m pip install customtkinter
        )
    )
)

:: ---- Step 2: Check / Download scrcpy (includes adb) ----
echo.
echo [2/4] Checking scrcpy ^& adb...
set "SCRCPY_FOUND="
for /r "%~dp0" %%F in (scrcpy.exe) do (
    if not defined SCRCPY_FOUND set "SCRCPY_FOUND=%%F"
)
if not defined SCRCPY_FOUND (
    for /f "delims=" %%F in ('where scrcpy 2^>nul') do (
        if not defined SCRCPY_FOUND set "SCRCPY_FOUND=%%F"
    )
)

if defined SCRCPY_FOUND (
    echo       OK: !SCRCPY_FOUND!
) else (
    echo       Downloading latest scrcpy-win64 from GitHub...
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "$ErrorActionPreference='Stop'; " ^
        "[Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; " ^
        "$rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/Genymobile/scrcpy/releases/latest' -Headers @{'User-Agent'='Kurayami-Setup'}; " ^
        "$asset = $rel.assets | Where-Object { $_.name -match 'win64.*\.zip$' } | Select-Object -First 1; " ^
        "if (-not $asset) { throw 'Could not find scrcpy win64 zip in latest release.' }; " ^
        "$zip = Join-Path $env:TEMP 'scrcpy-win64.zip'; " ^
        "Write-Host ('      Downloading ' + $asset.name + '...'); " ^
        "Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $zip; " ^
        "$tmp = Join-Path $env:TEMP 'scrcpy-extract'; " ^
        "if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }; " ^
        "Expand-Archive -Path $zip -DestinationPath $tmp -Force; " ^
        "$inner = Get-ChildItem $tmp -Directory | Select-Object -First 1; " ^
        "$dest = Join-Path '%~dp0' 'scrcpy'; " ^
        "if (Test-Path $dest) { Remove-Item $dest -Recurse -Force }; " ^
        "Move-Item $inner.FullName $dest; " ^
        "Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue; " ^
        "Write-Host ('      Installed scrcpy to: ' + $dest)"
    if !errorlevel! neq 0 (
        echo [WARN] Auto-download failed. You can manually download scrcpy-win64 from:
        echo        https://github.com/Genymobile/scrcpy/releases
        echo        and extract it into: "%~dp0scrcpy"
    )
)

:: ---- Step 3: Check / Install FFmpeg ----
echo.
echo [3/4] Checking FFmpeg (for MP4 remux, trimming ^& optional upscale)...
where ffmpeg >nul 2>nul
if %errorlevel% equ 0 (
    echo       OK: FFmpeg found on PATH.
) else (
    where winget >nul 2>nul
    if !errorlevel! equ 0 (
        set /p "INST_FF=      FFmpeg not found. Install FFmpeg automatically via winget? (Y/N, default Y): "
        if /i "!INST_FF!"=="" set "INST_FF=Y"
        if /i "!INST_FF!"=="Y" (
            winget install -e --id Gyan.FFmpeg --accept-package-agreements --accept-source-agreements
        )
    ) else (
        echo [INFO] FFmpeg not found. Recordings still work in .mkv; install FFmpeg later for MP4 remux ^& trimming.
    )
)

:: ---- Step 4: Create Desktop Shortcut (pure PowerShell — works without Python!) ----
echo.
echo [4/4] Creating Desktop shortcut...
if "!USE_EXE!"=="1" (
    set "SC_TARGET=%~dp0Kurayami.exe"
) else (
    set "SC_TARGET=%~dp0Launch_GUI.bat"
)
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$ws = New-Object -ComObject WScript.Shell; " ^
    "$lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Kurayami.lnk'; " ^
    "$sc = $ws.CreateShortcut($lnk); " ^
    "$sc.TargetPath = '!SC_TARGET!'; " ^
    "$sc.WorkingDirectory = '%~dp0'; " ^
    "$ico = Join-Path '%~dp0' 'assets\kurayami.ico'; " ^
    "if (Test-Path $ico) { $sc.IconLocation = ($ico + ',0') } elseif ('!USE_EXE!' -eq '1') { $sc.IconLocation = ('!SC_TARGET!' + ',0') }; " ^
    "$sc.Description = 'Kurayami - Android Screen & Audio Recorder'; " ^
    "$sc.Save(); " ^
    "Write-Host ('      Desktop shortcut created: ' + $lnk)"

echo.
echo ================================================================
echo   Setup Complete!
echo ================================================================
echo.
echo Optional: Would you like to link Google Drive for auto-upload? (Y/N, default N)
set /p "DO_GD=Select: "
if /i "!DO_GD!"=="Y" (
    call "%~dp0Setup_GDrive.bat"
)

echo.
set /p "LAUNCH_NOW=Launch Kurayami now? (Y/N, default Y): "
if /i "!LAUNCH_NOW!"=="" set "LAUNCH_NOW=Y"
if /i "!LAUNCH_NOW!"=="Y" (
    if "!USE_EXE!"=="1" (
        start "" "%~dp0Kurayami.exe"
    ) else (
        call "%~dp0Launch_GUI.bat"
    )
)
exit /b 0
