@echo off
title Quis Compute Worker - v2.0 Control Panel
cd /d "%~dp0"
rem Python is required. The Microsoft Store "python.exe" alias is NOT Python, so test it for real.
set "PY="
python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY ( py -3 -c "import sys" >nul 2>&1 && set "PY=py -3" )
if not defined PY (
    for /f "delims=" %%P in ('powershell -NoProfile -Command "Get-ChildItem $env:LOCALAPPDATA\Programs\Python\Python*\python.exe,C:\Python*\python.exe -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty FullName"') do set "PY="%%P""
)
if not defined PY (
    echo [QuisWorker] Python 3 not found. Install it with:  winget install Python.Python.3.12
    echo [QuisWorker] Starting the no-Python worker instead ^(start-david-worker.bat^).
    call "%~dp0start-david-worker.bat"
    exit /b
)
if exist "%~dp0NO-AUTOUPDATE" goto run
echo [QuisWorker] Checking for script updates...
rem Download to .new first and only replace the local file when the download is complete.
powershell -NoProfile -ExecutionPolicy Bypass -Command "$u='https://raw.githubusercontent.com/nunomaximusai/quis-compute-worker/main/'; foreach($f in 'worker_control.py','vram_guard.py'){ try { iwr ($u+$f) -OutFile ($f+'.new') -TimeoutSec 6 -ErrorAction Stop; if((Get-Item ($f+'.new')).Length -gt 1000){ Move-Item ($f+'.new') $f -Force; Write-Host \"[QuisWorker] Updated $f\" } else { Remove-Item ($f+'.new') -Force } } catch { Remove-Item ($f+'.new') -Force -ErrorAction SilentlyContinue; Write-Host '[QuisWorker] Offline - using local copy.' } }"
:run
%PY% -B "%~dp0worker_control.py"
if %errorlevel% neq 0 (
    echo [QuisWorker] Launch failed with error %errorlevel%.
    pause
)
