@echo off
setlocal EnableDelayedExpansion
set "SCRIPT=%~dp0item_giver.py"
set "PYTHONDONTWRITEBYTECODE=1"

where py >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" py -3 -B "%SCRIPT%" %*
    exit /b 0
)

where pythonw >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" pythonw -B "%SCRIPT%" %*
    exit /b 0
)

where python >nul 2>&1
if %ERRORLEVEL%==0 (
    start "" python -B "%SCRIPT%" %*
    exit /b 0
)

echo Python 3.10+ not found in PATH. Install Python or add it to PATH.
pause
exit /b 1
