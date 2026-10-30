@echo off
REM AP Citizen 360 - Startup Script for Windows
cd /d "%~dp0"

IF EXIST ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
)

python run.py %*

