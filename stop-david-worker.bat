@echo off
taskkill /F /IM rpc-server.exe >nul 2>&1
taskkill /F /IM ggml-rpc-server.exe >nul 2>&1
echo Project Quis LAN GPU Worker stopped. Your PC is 100%% yours!
timeout /t 3 >nul
