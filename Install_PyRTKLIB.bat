@echo off
rem Install PyRTKLIB into a virtual environment (.venv) next to this file.
rem Run again at any time to update the installation after code changes.
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python was not found on PATH. Install Python 3.10 or later from python.org
    echo and tick "Add python.exe to PATH", then run this file again.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment in %CD%\.venv ...
    python -m venv .venv || goto :error
)

echo Installing PyRTKLIB and its dependencies ...
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto :error
".venv\Scripts\python.exe" -m pip install -e ".[serial]" || goto :error

echo.
echo PyRTKLIB installed. Start it with Run_PyRTKLIB.bat
pause
exit /b 0

:error
echo.
echo Installation failed, see the messages above.
pause
exit /b 1
