@echo off
title Project Indomitus - GPU (:50052) + CPU/RAM (:50053) Worker
cd /d "%~dp0"
REM Firewall guard first: the RPC server has no password, so only LAN + Tailscale may connect.
if not exist "%~dp0secure-firewall.ps1" powershell -NoProfile -Command "try { iwr -UseBasicParsing 'https://raw.githubusercontent.com/nunomaximusai/indomitus-compute-worker/main/secure-firewall.ps1' -OutFile '%~dp0secure-firewall.ps1' -TimeoutSec 8 } catch {}" >nul 2>&1
if not exist "%~dp0secure-firewall.ps1" (
    echo [ERROR] secure-firewall.ps1 missing and could not be downloaded. Worker NOT started.
    pause
    exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0secure-firewall.ps1" -Check >nul 2>&1
if errorlevel 1 powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0secure-firewall.ps1"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0secure-firewall.ps1" -Check >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Firewall protection is not in place, so the worker was NOT started.
    echo         Run again and click Yes on the Windows prompt.
    pause
    exit /b 1
)
taskkill /F /IM ggml-rpc-server.exe >nul 2>&1
echo ========================================================
echo  Project Indomitus - Dual-Port Compute Worker
echo   - GPU (RTX 5080)  : Port 50052
echo   - CPU + 32GB RAM  : Port 50053
echo   - Specs beacon     : Port 50054 (hardware info only)
echo   - Reachable from   : this LAN + Tailscale only (firewall)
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
