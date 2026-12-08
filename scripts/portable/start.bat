@echo off
setlocal
if not defined PYTOOLBOX_STATE_DIR set "PYTOOLBOX_STATE_DIR=%~dp0state"
if /i "%~1"=="--debug" goto :debug
start "" "%~dp0runtime\pythonw.exe" "%~dp0runtime\_portable_launcher.py" %*
exit /b 0

:debug
shift
"%~dp0runtime\python.exe" "%~dp0runtime\_portable_launcher.py" %1 %2 %3 %4 %5 %6 %7 %8 %9
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" pause
exit /b %EXIT_CODE%
