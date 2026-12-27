@echo off
setlocal EnableDelayedExpansion
title KurayamiRec - One-Time Google Drive Login (rclone)
cd /d "%~dp0"

set "RCLONE_EXE="
for /r "%~dp0" %%F in (rclone.exe) do (
    if not defined RCLONE_EXE set "RCLONE_EXE=%%F"
)
if not defined RCLONE_EXE (
    for /f "delims=" %%F in ('where rclone 2^>nul') do (
        if not defined RCLONE_EXE set "RCLONE_EXE=%%F"
    )
)

if not defined RCLONE_EXE (
    echo [1/4] Downloading rclone for Windows...
    powershell -NoProfile -ExecutionPolicy Bypass -Command "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12; $zip = Join-Path $env:TEMP 'rclone.zip'; Invoke-WebRequest -Uri 'https://downloads.rclone.org/rclone-current-windows-amd64.zip' -OutFile $zip; Expand-Archive -Path $zip -DestinationPath '%~dp0' -Force; Remove-Item $zip -Force -ErrorAction SilentlyContinue"
    for /r "%~dp0" %%F in (rclone.exe) do (
        if not defined RCLONE_EXE set "RCLONE_EXE=%%F"
    )
)

if not defined RCLONE_EXE (
    echo.
    echo [ERROR] Failed to download rclone.exe. Check your internet connection and try again.
    pause
    exit /b 1
)

echo [2/4] Opening browser to sign in to Google Drive as remote "gdrive"...
echo       (Sign in with your Google account and click Allow)
"%RCLONE_EXE%" config create gdrive drive
if errorlevel 1 (
    echo.
    echo [ERROR] Google Drive authorization did not complete. Please run Setup_GDrive.bat again.
    pause
    exit /b 1
)

echo.
echo [3/4] Creating "KurayamiRec" folder in your Google Drive...
"%RCLONE_EXE%" mkdir gdrive:KurayamiRec
if errorlevel 1 (
    echo [ERROR] Could not connect to Google Drive. Please run Setup_GDrive.bat again.
    pause
    exit /b 1
)

echo [4/4] Fetching your Google Drive folder link...
set "GDRIVE_URL=https://drive.google.com/drive/my-drive"
for /f "usebackq delims=" %%U in (`powershell -NoProfile -ExecutionPolicy Bypass -Command "$raw = & '%RCLONE_EXE%' lsjson --stat 'gdrive:KurayamiRec' 2>$null; if ($raw) { $j = $raw | ConvertFrom-Json; if ($j.ID) { Write-Output ('https://drive.google.com/drive/folders/' + $j.ID) } }"`) do (
    set "GDRIVE_URL=%%U"
)

echo.
echo ================================================================
echo  Google Drive is READY!
echo  Folder: gdrive:KurayamiRec
echo  Link:   !GDRIVE_URL!
echo ================================================================
echo.
echo You can now tick "Use Google Drive Only" or click "Upload Clips" in KurayamiRec.
pause
