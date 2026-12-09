@echo off
title Quis Compute Worker - v2.0 Control Panel
cd /d "%~dp0"
echo [QuisWorker] Checking for updates...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { $b='https://raw.githubusercontent.com/nunomaximusai/quis-compute-worker/main'; iwr "$b/worker_control.py" -OutFile 'worker_control.py' -TimeoutSec 6; iwr "$b/vram_guard.py" -OutFile 'vram_guard.py' -TimeoutSec 6; iwr "$b/start-david-worker.bat" -OutFile 'start-david-worker.bat' -TimeoutSec 6; Write-Host '[QuisWorker] Updated!' } catch { Write-Host '[QuisWorker] Offline - using local copy.' }"
py --version >nul 2>&1
if %errorlevel%==0 (
    py -B "%~dp0worker_control.py"
    goto :end
)
for /f "delims=" %%P in ('powershell -NoProfile -Command "Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe","C:\Python*\python.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName"') do (
    "%%P" -B "%~dp0worker_control.py"
    goto :end
)
echo [QuisWorker] Python not installed on this PC - launching dual-port GPU + CPU/RAM worker directly!
call "%~dp0start-david-worker.bat"
:end
