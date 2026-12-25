@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Missing .venv\Scripts\python.exe
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pianosheet.ui %*
if errorlevel 1 (
    echo.
    echo [ERROR] PianoSheet Studio exited with error code %errorlevel%.
    pause
)
