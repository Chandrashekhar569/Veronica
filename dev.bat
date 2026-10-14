@echo off
title VERONICA Launcher
echo ===================================================
echo             VERONICA SYSTEM LAUNCHER
echo ===================================================
echo.

REM Check if Python virtual environment exists, if not, prompt
if not exist ".venv" (
    echo [WARNING] .venv directory not found. Trying uv run...
)

echo [SYS] Launching Veronica Voice AI Backend...
start "Veronica Backend" cmd /k "uv run python -m veronica"

echo [SYS] Launching Veronica HUD UI Frontend...
start "Veronica HUD UI" cmd /c "cd UI && cmd /c npm run dev"

echo.
echo ===================================================
echo  All systems launched! 
echo  - Voice assistant is running in its own terminal.
echo  - UI dev server is running in its own terminal.
echo  - Interview Studio: http://localhost:8080/interview (its API starts with the UI)
echo  - Open http://localhost:3000 in your browser to view HUD.
echo ===================================================
echo.
pause
