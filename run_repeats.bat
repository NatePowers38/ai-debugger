@echo off
cd /d "%~dp0"
echo Starting LM Studio server (fine if it is already running)...
call lms server start
echo.
echo ===== Repeat run 2 =====
python run_local.py --run 2
echo.
echo ===== Repeat run 3 =====
python run_local.py --run 3
echo.
echo ===== All runs compared =====
python run_local.py --compare
echo.
echo Finished. You can close this window.
pause
