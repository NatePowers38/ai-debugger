@echo off
cd /d "%~dp0"
call lms server start
echo.
echo ===== Timed run 4 =====
python run_local.py --run 4
echo.
echo ===== All runs compared =====
python run_local.py --compare
echo.
echo Finished. You can close this window.
pause
