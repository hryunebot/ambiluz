@echo off
setlocal
cd /d "%~dp0"
runtime\python.exe -B -X utf8 bench\verify.py --paired
set "result=%errorlevel%"
if /i not "%~1"=="--batch" pause
exit /b %result%
