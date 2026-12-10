@echo off
rem Low-impact mode: restart the workers at BELOW-NORMAL priority with only 2 CPU threads.
rem The GPU worker stays available but yields to games. For zero impact use stop-david-worker.bat.
cd /d "%~dp0"
set "QUIS_PRIORITY=BELOWNORMAL"
set "QUIS_CPU_THREADS=2"
call "%~dp0start-david-worker.bat"
