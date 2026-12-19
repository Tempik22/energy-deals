@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    py -3.13 -m venv .venv
    if errorlevel 1 goto failure
)
".venv\Scripts\python.exe" -c "import playwright" >nul 2>nul
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt
    if errorlevel 1 goto failure
)
start "" ".venv\Scripts\pythonw.exe" "%~dp0app.py"
exit /b 0

:failure
echo Could not start Energy Deals. Check Python 3.13 and the installation output.
pause
exit /b 1
