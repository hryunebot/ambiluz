@echo off
setlocal
cd /d "%~dp0"
start "" "%~dp0runtime\pythonw.exe" -B -X utf8 -m ambiluz.trace_viewer
exit /b %errorlevel%
