@echo off
rem Sync this folder with the GitHub repo and refresh the Python environment.
rem Usage: double-click update.bat, or run it from a command prompt.
setlocal
cd /d "%~dp0"
call scripts\find_tools.bat

if not defined HAVE_GIT (
  echo Git for Windows is not installed, or not on PATH.
  echo Install it from https://git-scm.com/download/win ^(default options are fine^),
  echo then close this window and run update.bat again.
  goto :fail
)
if not exist ".git\" (
  echo This folder has no git history - it was probably downloaded as a ZIP.
  echo A ZIP copy cannot be updated. Get a git copy instead, in a command prompt:
  echo   cd %%USERPROFILE%%
  echo   git clone https://github.com/josephrwright/die-compaction-dem
  echo Then use update.bat and start.bat from the new die-compaction-dem folder.
  goto :fail
)

rem Refuse to pull over uncommitted edits to tracked files
for /f %%i in ('git status --porcelain --untracked-files=no') do (
  echo You have local changes to tracked files:
  git status --short --untracked-files=no
  echo Commit or discard them, then run update again.
  goto :fail
)

for /f %%b in ('git rev-parse --abbrev-ref HEAD') do set BRANCH=%%b
for /f %%h in ('git rev-parse --short HEAD') do set BEFORE=%%h
git fetch origin || goto :fail
git merge --ff-only origin/%BRANCH% || goto :fail
for /f %%h in ('git rev-parse --short HEAD') do set AFTER=%%h
if "%BEFORE%"=="%AFTER%" (echo Already up to date: %BRANCH% @ %AFTER%) else (echo Updated %BRANCH%: %BEFORE% -^> %AFTER% & git log --oneline %BEFORE%..%AFTER%)

if not exist ".venv\Scripts\python.exe" (
  if not defined PYEXE goto :nopython
  echo Creating Python environment in .venv using %PYEXE% ...
  %PYEXE% -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet -e ".[dashboard,dev]" || goto :fail
echo Environment ready. Start the dashboard with start.bat
pause
exit /b 0

:nopython
echo Could not find Python 3.10 or newer.
echo If it is installed, point to python.exe ^(not the Start-menu shortcut^), e.g.:
echo   set PYTHON=%%LOCALAPPDATA%%\Programs\Python\Python315\python.exe
echo   update.bat

:fail
echo Update failed.
pause
exit /b 1
