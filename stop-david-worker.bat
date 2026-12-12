@echo off
taskkill /F /IM rpc-server.exe >nul 2>&1
taskkill /F /IM ggml-rpc-server.exe >nul 2>&1
powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \"Name='powershell.exe'\" | Where-Object { $_.CommandLine -like '*specs-beacon.ps1*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }" >nul 2>&1
echo Project Indomitus LAN GPU Worker stopped. Your PC is 100%% yours!
timeout /t 3 >nul
