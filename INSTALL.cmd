@echo off
rem Ambiluz: install for the current user (no admin rights). Run from the unpacked folder.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
pause
