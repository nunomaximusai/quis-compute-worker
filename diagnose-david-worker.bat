@echo off
title Indomitus worker DIAGNOSTIC (visible, logs to this folder)
cd /d "%~dp0"
REM Run this on David's PC INSTEAD of start-david-worker.bat while the 32B model loads from Rook.
REM It keeps the rpc-server in a visible window and records GPU temp/VRAM/power every 2 s,
REM so we can see whether it dies from heat, VRAM, or a crash. Logs: diag-rpc.log, diag-gpu.csv
taskkill /F /IM ggml-rpc-server.exe >nul 2>&1
echo --- rpc-server version --- > diag-rpc.log
ggml-rpc-server.exe --version >> diag-rpc.log 2>&1
type diag-rpc.log
start "gpu-sampler" /MIN cmd /c "nvidia-smi --query-gpu=timestamp,temperature.gpu,memory.used,memory.total,power.draw,clocks.sm,utilization.gpu --format=csv -l 2 > diag-gpu.csv"
echo Starting GPU worker in THIS window. Leave it open, start the 32B load on Rook, and note when it drops.
ggml-rpc-server.exe -H 0.0.0.0 -p 50052 >> diag-rpc.log 2>&1
echo.
echo rpc-server EXITED with code %errorlevel% at %time% >> diag-rpc.log
echo rpc-server EXITED with code %errorlevel% at %time%
taskkill /F /FI "WINDOWTITLE eq gpu-sampler*" >nul 2>&1
echo Send diag-rpc.log and diag-gpu.csv back. 
pause
