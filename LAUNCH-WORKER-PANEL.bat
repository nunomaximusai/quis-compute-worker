@echo off
title Quis Compute Worker - v2.0 Control Panel
cd /d "%~dp0"
echo [QuisWorker] Checking for script updates...
powershell -NoProfile -ExecutionPolicy Bypass -Command "try { iwr 'https://raw.githubusercontent.com/nunomaximusai/quis-compute-worker/main/worker_control.py' -OutFile 'worker_control.py' -TimeoutSec 6; iwr 'https://raw.githubusercontent.com/nunomaximusai/quis-compute-worker/main/vram_guard.py' -OutFile 'vram_guard.py' -TimeoutSec 6; Write-Host '[QuisWorker] Updated!' } catch { Write-Host '[QuisWorker] Offline - using local copy.' }"
python -B "%~dp0worker_control.py"
if %errorlevel% neq 0 (
    echo [QuisWorker] Launch failed with error %errorlevel%.
    pause
)
