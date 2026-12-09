@echo off
rem Make sure .venv exists, uses the PYTHON from local.cfg, and has the package installed.
rem CALLed after scripts\find_tools.bat. Optional argument: --reinstall
rem Exit codes: 0 ok, 1 failed, 2 no usable Python to create .venv
set "HAVEPY="
if exist ".venv\diegen-python.txt" set /p HAVEPY=<".venv\diegen-python.txt"
if not exist ".venv\Scripts\python.exe" goto :create
if not defined CFG_PYTHON goto :installed
if defined PYBAD goto :installed
if "%HAVEPY%"=="%CFG_PYTHON%" goto :installed
echo PYTHON in local.cfg changed; rebuilding .venv ...
rmdir /s /q .venv

:create
if not defined PYEXE exit /b 2
echo Creating Python environment in .venv using %PYEXE% ...
%PYEXE% -m venv .venv
if errorlevel 1 exit /b 1
> ".venv\diegen-python.txt" (<nul set /p "=%CFG_PYTHON%")
".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet -e ".[dashboard,dev]"
if errorlevel 1 exit /b 1
exit /b 0

:installed
if /i "%~1"=="--reinstall" goto :reinstall
".venv\Scripts\python.exe" -c "import dash, waitress, diegen.localcfg" >nul 2>&1
if not errorlevel 1 exit /b 0
:reinstall
".venv\Scripts\python.exe" -m pip install --quiet -e ".[dashboard,dev]"
if errorlevel 1 exit /b 1
exit /b 0
