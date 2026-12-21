@echo off
setlocal
cd /d "%~dp0"
set "QT_QPA_PLATFORM=offscreen"
set "PYTEST_DISABLE_PLUGIN_AUTOLOAD=1"
runtime\python.exe -B -X utf8 packaging\check_runtime.py
if errorlevel 1 goto fail
call Start.cmd --self-check
if errorlevel 1 goto fail
runtime\python.exe -B -X utf8 -m pytest -W error -q -p no:cacheprovider src\tests
if errorlevel 1 goto fail
runtime\python.exe -B -X utf8 -m ambiluz.trace_viewer --self-check
if errorlevel 1 goto fail
runtime\python.exe -B -X utf8 bench\verify.py
if errorlevel 1 goto fail
runtime\python.exe -B -X utf8 bench\review_regression.py --check-only
if errorlevel 1 goto fail
runtime\python.exe -B -X utf8 bench\anime_test.py --quick
if errorlevel 1 goto fail
runtime\python.exe -B -X utf8 bench\site_test.py --check
if errorlevel 1 goto fail
call OperaCheck.cmd --self-check
if errorlevel 1 goto fail
echo Offline tests passed.
if /i not "%~1"=="--batch" pause
exit /b 0
:fail
echo Offline checks failed.
if /i not "%~1"=="--batch" pause
exit /b 1
