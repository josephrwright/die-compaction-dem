@echo off
rem Start the diegen dashboard. Address comes from local.cfg (PORT, HOST).
rem Usage: double-click start.bat, or "start.bat 8600" to override the port for this run.
setlocal
cd /d "%~dp0"
call scripts\find_tools.bat
if defined PYBAD goto :fail
call scripts\ensure_venv.bat
if errorlevel 2 goto :nopython
if errorlevel 1 goto :fail

if "%~1"=="" (
  ".venv\Scripts\python.exe" app\dashboard.py
) else (
  ".venv\Scripts\python.exe" app\dashboard.py --port %1
)
exit /b 0

:nopython
echo Could not find Python 3.10 or newer.
echo Set PYTHON in local.cfg to the full path of python.exe, for example
echo   PYTHON=C:\Users\%USERNAME%\AppData\Local\Programs\Python\Python313\python.exe

:fail
echo Start failed.
pause
exit /b 1
