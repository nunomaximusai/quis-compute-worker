@echo off
rem Self-elevating launcher for FIX-ETHERNET-SPEED.ps1 (needs Administrator to change NIC settings).
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0FIX-ETHERNET-SPEED.ps1"
pause
