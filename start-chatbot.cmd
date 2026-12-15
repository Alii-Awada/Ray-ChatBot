@echo off
rem Double-click to start the chatbot platform (Docker Desktop must be installed).
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0chatbot.ps1" start %*
echo.
pause
