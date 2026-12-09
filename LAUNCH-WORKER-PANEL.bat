@echo off
title Quis Compute Worker - v2.0 Control Panel (Auto-Update)
cd /d "%~dp0"
echo [QuisWorker] Checking for Control Panel updates (scripts only)...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "try { $b='https://raw.githubusercontent.com/nunomaximusai/quis-compute-worker/main'; " ^
  "iwr \"$b/worker_control.py\" -OutFile 'worker_control.py' -TimeoutSec 5; " ^
  "iwr \"$b/vram_guard.py\" -OutFile 'vram_guard.py' -TimeoutSec 5; " ^
  "Write-Host '[QuisWorker] Up to date!' } catch { Write-Host '[QuisWorker] Offline - launching local copy.' }"
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw -B "%~dp0worker_control.py"
) else (
    python -B "%~dp0worker_control.py"
)
