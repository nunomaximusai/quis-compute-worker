@echo off
setlocal
set "PYTHONDONTWRITEBYTECODE=1"
set "PACK_DIR=%~dp0"
if "%PACK_DIR:~-1%"=="\" set "PACK_DIR=%PACK_DIR:~0,-1%"

where pythonw.exe >nul 2>&1
if %errorlevel%==0 (
    start "" /D "%PACK_DIR%" pythonw.exe -B "%PACK_DIR%\worker_control.py"
    exit /b 0
)

where pyw.exe >nul 2>&1
if %errorlevel%==0 (
    start "" /D "%PACK_DIR%" pyw.exe -3 -B "%PACK_DIR%\worker_control.py"
    exit /b 0
)

for /d %%P in ("%LocalAppData%\Programs\Python\Python3*") do (
    if exist "%%~P\pythonw.exe" (
        start "" /D "%PACK_DIR%" "%%~P\pythonw.exe" -B "%PACK_DIR%\worker_control.py"
        exit /b 0
    )
)

echo [Quis Worker] Python 3 with tkinter is required to open the Control Panel.
echo You can still run start-david-worker.bat directly, or install Python 3 from python.org.
pause
exit /b 1
