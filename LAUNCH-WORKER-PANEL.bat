@echo off
title Indomitus Compute Worker - v2.0 Control Panel
cd /d "%~dp0"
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
