@echo off
title Space Marine Power Tools - Patcher
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found. Install Python 3.10 or newer from https://www.python.org/downloads/
    echo and tick "Add python.exe to PATH" during setup, then run this again.
    pause
    exit /b 1
)

echo Space Marine Power Tools - rebuilds the mod from your installed game files.
echo Close the game before continuing.
echo.
echo   1. Choose tools and install
echo   2. Uninstall everything
echo.
choice /c 12 /n /m "Choose 1 or 2: "

if %errorlevel%==2 (
    python smpt.py --uninstall
) else (
    python smpt.py
)
echo.
pause
