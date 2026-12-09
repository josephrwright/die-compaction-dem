@echo off
rem Start the diegen dashboard in your browser.
rem Usage: double-click start.bat, or "start.bat 8600" for another port.
setlocal
cd /d "%~dp0"
call scripts\find_tools.bat

if not exist ".venv\Scripts\python.exe" (
  if not defined PYEXE goto :nopython
  echo First run: creating Python environment in .venv using %PYEXE% ...
  %PYEXE% -m venv .venv || goto :fail
  ".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
  ".venv\Scripts\python.exe" -m pip install --quiet -e ".[dashboard,dev]" || goto :fail
)
".venv\Scripts\python.exe" -c "import dash, waitress" 2>nul || ".venv\Scripts\python.exe" -m pip install --quiet -e ".[dashboard,dev]" || goto :fail

set PORT=%1
if "%PORT%"=="" set PORT=8501
".venv\Scripts\python.exe" app\dashboard.py --port %PORT%
exit /b 0

:nopython
echo Could not find Python 3.10 or newer.
echo If it is installed, point to python.exe ^(not the Start-menu shortcut^), e.g.:
echo   set PYTHON=%%LOCALAPPDATA%%\Programs\Python\Python315\python.exe
echo   start.bat

:fail
echo Start failed.
pause
exit /b 1
