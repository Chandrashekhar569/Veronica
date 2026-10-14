@echo off
title Gmail Re-Authentication — Veronica AI
cd /d "%~dp0"
echo ========================================================
echo         VERONICA AI — GMAIL RE-AUTHENTICATION        
echo ========================================================
echo.
call .venv\Scripts\activate.bat
uv run authenticate_gmail.py
echo.
pause
