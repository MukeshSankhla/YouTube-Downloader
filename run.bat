@echo off
title ApexTube Launcher
echo ===================================================
echo             ApexTube Downloader Launcher
echo ===================================================
echo.

:: Check if Python is installed
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not in system PATH.
    echo Please install Python 3.8+ and try again.
    pause
    exit /b 1
)

:: Set up virtual environment
if not exist ".venv" (
    echo [INFO] Creating virtual environment - .venv...
    python -m venv .venv
    if %errorlevel% neq 0 (
        echo [ERROR] Failed to create virtual environment.
        pause
        exit /b 1
    )
)

echo [INFO] Activating virtual environment...
call .venv\Scripts\activate

echo [INFO] Checking / Installing dependencies...
python -m pip install --upgrade pip >nul
pip install -r requirements.txt

echo.
echo [SUCCESS] Dependencies verified.
echo [INFO] Launching ApexTube local server...
echo.

python app.py

pause
