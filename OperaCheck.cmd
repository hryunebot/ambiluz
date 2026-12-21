@echo off
setlocal
cd /d "%~dp0"
runtime\python.exe -B -X utf8 -m ambiluz.opera_check %*
set "result=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %result%
