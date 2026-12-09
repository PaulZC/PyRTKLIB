@echo off
rem Start the PyRTKLIB launcher from the virtual environment (.venv).
rem Add "--tool RTKCONV" to open RTKCONV directly.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo PyRTKLIB is not installed yet. Run Install_PyRTKLIB.bat first.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" -m pyrtklib %*
if errorlevel 1 pause
