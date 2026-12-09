@echo off
rem Shared by update.bat and start.bat (CALLed from the repo root; the variables it sets stay visible).
rem Reads local.cfg (created from local.cfg.example on first run) into CFG_* variables,
rem finds Git, and picks the Python used to build .venv:
rem   PYEXE  = command to run it ("py -3", python, or a quoted path)
rem   PYBAD  = set when local.cfg names a PYTHON that does not work

rem ---- local.cfg ------------------------------------------------------------
if exist "local.cfg" goto :readcfg
if not exist "local.cfg.example" goto :git
copy /y "local.cfg.example" "local.cfg" >nul
echo Created local.cfg - your settings for this computer. Edit it to set PYTHON, PORT, ...
:readcfg
set "CFG_PYTHON="
for /f "usebackq eol=# tokens=1* delims==" %%a in ("local.cfg") do set "CFG_%%a=%%~b"

rem ---- Git -----------------------------------------------------------------
:git
set "HAVE_GIT="
where git >nul 2>&1 && set "HAVE_GIT=1"
if not defined HAVE_GIT if exist "%ProgramFiles%\Git\cmd\git.exe" set "PATH=%ProgramFiles%\Git\cmd;%PATH%" & set "HAVE_GIT=1"
if not defined HAVE_GIT if exist "%LOCALAPPDATA%\Programs\Git\cmd\git.exe" set "PATH=%LOCALAPPDATA%\Programs\Git\cmd;%PATH%" & set "HAVE_GIT=1"

rem ---- Python --------------------------------------------------------------
set "PYEXE="
set "PYBAD="
set "PYCHECK=import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if not defined CFG_PYTHON goto :autodetect
"%CFG_PYTHON%" -c "%PYCHECK%" >nul 2>&1
if errorlevel 1 goto :cfgbad
set PYEXE="%CFG_PYTHON%"
goto :pydone
:cfgbad
echo PYTHON in local.cfg is not a working Python 3.10+:
echo   %CFG_PYTHON%
echo Point it at python.exe itself, not a Start-menu shortcut.
set "PYBAD=1"
goto :pydone

:autodetect
if defined PYTHON "%PYTHON%" -c "%PYCHECK%" >nul 2>&1 && set PYEXE="%PYTHON%"
if defined PYEXE goto :pydone
py -3 -c "%PYCHECK%" >nul 2>&1 && set "PYEXE=py -3"
if defined PYEXE goto :pydone
python -c "%PYCHECK%" >nul 2>&1 && set "PYEXE=python"
if defined PYEXE goto :pydone
rem Standard install folders of the python.org installer; the last match wins.
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do (
  if exist "%%~D\python.exe" "%%~D\python.exe" -c "%PYCHECK%" >nul 2>&1 && set PYEXE="%%~D\python.exe"
)
:pydone
exit /b 0
