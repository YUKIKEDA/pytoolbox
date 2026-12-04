@echo off
setlocal
if not defined PYTOOLBOX_STATE_DIR set "PYTOOLBOX_STATE_DIR=%~dp0state"
"%~dp0runtime\python.exe" -c "from pytoolbox.cli import run; raise SystemExit(run())" %*
exit /b %ERRORLEVEL%
