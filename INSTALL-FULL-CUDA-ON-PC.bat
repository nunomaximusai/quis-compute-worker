@echo off
title Project Indomitus - Native Full-CUDA Worker Installer (b13090 Matched)
setlocal enabledelayedexpansion
set "TARGET=C:\IndomitusWorker"

echo ======================================================================
echo   Project Indomitus - Native Full-CUDA Worker Installer (b13090 CUDA 13.5 (RTX 50-Series Blackwell Ready))
echo ======================================================================
echo.
echo Installs Control Panel + official llama.cpp b13090 CUDA 13.5 (RTX 50-Series Blackwell Ready) into %TARGET%
echo  - Exact b13090 match with master PC for 100%% RPC compatibility
echo  - Zero AI models stored on this PC
echo  - Includes UNINSTALL-INDOMITUS-WORKER.bat
echo.
set /p "CONFIRM=Install to %TARGET%? (Y/N): "
if /I not "%CONFIRM%"=="Y" (
    echo Cancelled. Nothing was written to your PC.
    pause
    exit /b 0
)

if not exist "%TARGET%" mkdir "%TARGET%"
echo [1/3] Copying Control Panel files from USB...
xcopy "%~dp0*" "%TARGET%\" /E /I /Y /Q >nul

echo [2/3] Downloading official llama.cpp b13090 CUDA 13.5 (RTX 50-Series Blackwell Ready) (~730 MB)...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; " ^
  "Write-Host 'Downloading llama-b13090-bin-win-cuda-13.5-x64.zip (359 MB)...'; " ^
  "Invoke-WebRequest -Uri 'https://github.com/ggml-org/llama.cpp/releases/download/b13090/llama-b13090-bin-win-cuda-13.5-x64.zip' -OutFile '%TARGET%\cuda-bin.zip'; " ^
  "Expand-Archive -Path '%TARGET%\cuda-bin.zip' -DestinationPath '%TARGET%' -Force; " ^
  "Remove-Item '%TARGET%\cuda-bin.zip' -Force; " ^
  "Write-Host 'Downloading cudart-llama-bin-win-cuda-13.5-x64.zip (373 MB)...'; " ^
  "Invoke-WebRequest -Uri 'https://github.com/ggml-org/llama.cpp/releases/download/b13090/cudart-llama-bin-win-cuda-13.5-x64.zip' -OutFile '%TARGET%\cudart.zip'; " ^
  "Expand-Archive -Path '%TARGET%\cudart.zip' -DestinationPath '%TARGET%' -Force; " ^
  "Remove-Item '%TARGET%\cudart.zip' -Force; " ^
  "Write-Host 'Official b13090 CUDA 13.5 (RTX 50-Series Blackwell Ready) installed cleanly!'"

if errorlevel 1 (
    echo [WARN] CUDA download failed - Vulkan GPU fallback is still ready!
)

echo [3/3] Creating clean 1-click Uninstaller...
(
echo @echo off
echo echo Removing %TARGET%...
echo taskkill /IM ggml-rpc-server.exe /F ^>nul 2^>^&1
echo taskkill /IM rpc-server.exe /F ^>nul 2^>^&1
echo rd /S /Q "%TARGET%"
echo echo Removed cleanly!
echo pause
) > "%TARGET%\UNINSTALL-INDOMITUS-WORKER.bat"

echo.
echo DONE! Launch anytime via: %TARGET%\LAUNCH-WORKER-PANEL.bat
echo (Or %TARGET%\start-david-worker.bat if Python is not installed.)
pause
