@echo off
title Indomitus Compute Worker - v2.0 Control Panel
cd /d "%~dp0"
REM 1) auto-update from the Indomitus repo (safe: keeps backups, rolls back bad code, offline = keeps local copy)
if not exist "%~dp0update-worker.ps1" powershell -NoProfile -Command "try { iwr -UseBasicParsing 'https://raw.githubusercontent.com/nunomaximusai/indomitus-compute-worker/main/update-worker.ps1' -OutFile '%~dp0update-worker.ps1' -TimeoutSec 8 } catch {}" >nul 2>&1
if exist "%~dp0update-worker.ps1" (
    echo [IndomitusWorker] Checking for updates...
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update-worker.ps1"
)
REM 2) firewall guard: only your LAN + Tailscale may reach the worker (one-time Windows prompt)
if exist "%~dp0secure-firewall.ps1" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0secure-firewall.ps1" -Check >nul 2>&1
    if errorlevel 1 powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0secure-firewall.ps1"
)
py --version >nul 2>&1
if %errorlevel%==0 (
    py -B "%~dp0worker_control.py"
    goto :end
)
for /f "delims=" %%P in ('powershell -NoProfile -Command "Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe","C:\Python*\python.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName"') do (
    "%%P" -B "%~dp0worker_control.py"
    goto :end
)
echo [IndomitusWorker] Python not installed on this PC - launching dual-port GPU + CPU/RAM worker directly!
call "%~dp0start-david-worker.bat"
:end
