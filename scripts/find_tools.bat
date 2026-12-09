@echo off
rem Shared by update.bat and start.bat (called, so the variables it sets stay visible).
rem Finds Git and a Python 3.10+ interpreter even when they are not on PATH.
rem Sets PYEXE to the Python command to use. Override with:  set PYTHON=C:\path\to\python.exe

rem ---- Git -----------------------------------------------------------------
set "HAVE_GIT="
where git >nul 2>&1 && set "HAVE_GIT=1"
if not defined HAVE_GIT if exist "%ProgramFiles%\Git\cmd\git.exe" set "PATH=%ProgramFiles%\Git\cmd;%PATH%" & set "HAVE_GIT=1"
if not defined HAVE_GIT if exist "%LOCALAPPDATA%\Programs\Git\cmd\git.exe" set "PATH=%LOCALAPPDATA%\Programs\Git\cmd;%PATH%" & set "HAVE_GIT=1"

rem ---- Python --------------------------------------------------------------
set "PYEXE="
set "PYCHECK=import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if defined PYTHON (
  "%PYTHON%" -c "%PYCHECK%" >nul 2>&1 && set PYEXE="%PYTHON%"
)
if not defined PYEXE (
  py -3 -c "%PYCHECK%" >nul 2>&1 && set "PYEXE=py -3"
)
if not defined PYEXE (
  python -c "%PYCHECK%" >nul 2>&1 && set "PYEXE=python"
)
rem Standard per-user and all-users install folders (python.org installer). Newest found wins.
if not defined PYEXE (
  for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*" "%ProgramFiles%\Python3*") do (
    if exist "%%~D\python.exe" "%%~D\python.exe" -c "%PYCHECK%" >nul 2>&1 && set PYEXE="%%~D\python.exe"
  )
)
exit /b 0
