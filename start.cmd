@echo off
setlocal
cd /d "%~dp0"
python -B -X utf8 launch.py
if errorlevel 1 pause
endlocal
