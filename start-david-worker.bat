@echo off
title Project Quis - GPU (:50052) + CPU/RAM (:50053) Worker
setlocal
cd /d "%~dp0"
rem Optional: set QUIS_PRIORITY=BELOWNORMAL before running to start in background priority.
if "%QUIS_PRIORITY%"=="" set "QUIS_PRIORITY=NORMAL"
if "%QUIS_CPU_THREADS%"=="" set "QUIS_CPU_THREADS=8"
if /I not "%QUIS_PRIORITY%"=="NORMAL" if /I not "%QUIS_PRIORITY%"=="BELOWNORMAL" set "QUIS_PRIORITY=NORMAL"
taskkill /F /IM ggml-rpc-server.exe >nul 2>&1
echo ========================================================
echo  Project Quis - Dual-Port Compute Worker
echo   - GPU (RTX 5080)  : Port 50052
echo   - CPU + 32GB RAM  : Port 50053
echo   - Priority: %QUIS_PRIORITY%   CPU threads: %QUIS_CPU_THREADS%
echo  stop-david-worker.bat = OFF.  throttle-david-worker.bat = low impact.
echo ========================================================
if not exist "%~dp0ggml-rpc-server.exe" (
    echo [ERROR] ggml-rpc-server.exe not found.
    pause
    exit /b 1
)
rem Separate minimized windows (NOT /B): closing this launcher no longer kills the workers.
start "Quis GPU worker :50052" /MIN /%QUIS_PRIORITY% "%~dp0ggml-rpc-server.exe" -H 0.0.0.0 -p 50052
start "Quis CPU worker :50053" /MIN /%QUIS_PRIORITY% "%~dp0ggml-rpc-server.exe" -H 0.0.0.0 -p 50053 -d CPU -t %QUIS_CPU_THREADS%
echo Waiting for both ports to listen...
powershell -NoProfile -Command "$ok=@(); foreach($i in 1..20){ $l=@(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -in 50052,50053 } | Select-Object -Expand LocalPort -Unique); if($l.Count -ge 2){ $ok=$l; break }; Start-Sleep -Milliseconds 500 }; if($ok.Count -ge 2){ Write-Host '[OK] GPU :50052 and CPU/RAM :50053 are LISTENING' } else { Write-Host ('[WARN] Listening ports: ' + ($l -join ',') + ' - check GPU driver / firewall') }"
pause

