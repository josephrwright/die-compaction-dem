@echo off
rem Start the diegen dashboard in your browser.
rem Usage: double-click start.bat, or "start.bat 8600" for another port.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo First run: creating Python environment in .venv ...
  py -3 -m venv .venv 2>nul || python -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
  ".venv\Scripts\python.exe" -m pip install --quiet -e ".[dashboard,dev]" || goto :fail
)

".venv\Scripts\python.exe" -c "import dash, waitress" 2>nul || ".venv\Scripts\python.exe" -m pip install --quiet -e ".[dashboard,dev]"
set PORT=%1
if "%PORT%"=="" set PORT=8501
".venv\Scripts\python.exe" app\dashboard.py --port %PORT%
exit /b 0

:fail
echo Could not set up Python. Install Python 3.10+ from python.org and try again.
pause
exit /b 1
