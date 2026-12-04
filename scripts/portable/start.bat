@echo off
setlocal
if not defined PYTOOLBOX_STATE_DIR set "PYTOOLBOX_STATE_DIR=%~dp0state"
if /i "%~1"=="--debug" (
    shift
    "%~dp0runtime\python.exe" "%~dp0runtime\_portable_launcher.py" %*
    set "EXIT_CODE=%ERRORLEVEL%"
    if not "%EXIT_CODE%"=="0" pause
    exit /b %EXIT_CODE%
)
start "" "%~dp0runtime\pythonw.exe" "%~dp0runtime\_portable_launcher.py" %*
exit /b 0
