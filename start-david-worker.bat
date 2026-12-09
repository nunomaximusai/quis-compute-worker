@echo off
title Project Quis - LAN GPU Worker (Safe to Close Anytime)
echo ========================================================
echo  Project Quis - Stateless LAN GPU Worker (Port 50052)
echo  Zero models stored on this PC.
echo  Close this window anytime to stop immediately.
echo ========================================================
echo.
if exist "%~dp0rpc-server.exe" (
    "%~dp0rpc-server.exe" -H 0.0.0.0 -p 50052
) else if exist "%~dp0ggml-rpc-server.exe" (
    "%~dp0ggml-rpc-server.exe" -H 0.0.0.0 -p 50052
) else if exist "%~dp0bin\win-vulkan\ggml-rpc-server.exe" (
    echo [OK] Launching Universal Vulkan GPU Worker...
    "%~dp0bin\win-vulkan\ggml-rpc-server.exe" -H 0.0.0.0 -p 50052
) else (
    echo [ERROR] No rpc-server binary found. Run INSTALL-FULL-CUDA-ON-PC.bat first.
    pause
)
