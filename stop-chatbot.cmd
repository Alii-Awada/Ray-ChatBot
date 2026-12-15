@echo off
rem Double-click to stop the chatbot platform. Data and models are kept.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0chatbot.ps1" stop %*
echo.
pause
