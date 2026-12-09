@echo off
title Quis Compute Worker - v2.0 Control Panel
cd /d "%~dp0"
echo [QuisWorker] Checking for script updates...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { iwr 'https://raw.githubusercontent.com/nunomaximusai/quis-compute-worker/main/worker_control.py' -OutFile 'worker_control.py' -TimeoutSec 6; iwr 'https://raw.githubusercontent.com/nunomaximusai/quis-compute-worker/main/vram_guard.py' -OutFile 'vram_guard.py' -TimeoutSec 6; Write-Host '[QuisWorker] Updated!' } catch { Write-Host '[QuisWorker] Offline - using local copy.' }"
where py >nul 2>&1
if %errorlevel%==0 (
    py -B "%~dp0worker_control.py"
    goto :done
)
where python >nul 2>&1
if %errorlevel%==0 (
    python -B "%~dp0worker_control.py"
    goto :done
)
for /f "delims=" %%P in ('powershell -NoProfile -Command "Get-ChildItem "$env:LOCALAPPDATA\Programs\Python\Python*\python.exe" -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName"') do (
    "%%P" -B "%~dp0worker_control.py"
    goto :done
)
echo [QuisWorker] Python not found - launching headless GPU + CPU/RAM worker instead...
call "%~dp0start-david-worker.bat"
:done
if %errorlevel% neq 0 pause
