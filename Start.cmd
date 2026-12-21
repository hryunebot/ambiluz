@echo off
setlocal
cd /d "%~dp0"
if /i "%~1"=="--self-check" goto check
start "" "%~dp0runtime\pythonw.exe" -B -X utf8 -m ambiluz
exit /b %errorlevel%
:check
"%~dp0runtime\python.exe" -B -X utf8 -m ambiluz --self-check
exit /b %errorlevel%
