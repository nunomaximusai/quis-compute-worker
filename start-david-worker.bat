@echo off
title Project Indomitus - GPU (:50052) + CPU/RAM (:50053) Worker
cd /d "%~dp0"
taskkill /F /IM ggml-rpc-server.exe >nul 2>&1
echo ========================================================
echo  Project Indomitus - Dual-Port Compute Worker
echo   - GPU (RTX 5080)  : Port 50052
echo   - CPU + 32GB RAM  : Port 50053
echo   - Specs beacon     : Port 50054 (hardware info only)
echo  Run stop-david-worker.bat anytime to stop immediately.
echo ========================================================
if exist "%~dp0ggml-rpc-server.exe" (
    start "" /B "%~dp0ggml-rpc-server.exe" -H 0.0.0.0 -p 50052
    start "" /B "%~dp0ggml-rpc-server.exe" -H 0.0.0.0 -p 50053 -d CPU -t 8
    start "" /B powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0specs-beacon.ps1"
    echo [OK] Both GPU (:50052) and CPU/RAM (:50053) are LIVE!
    pause
) else (
    echo [ERROR] ggml-rpc-server.exe not found.
    pause
)
