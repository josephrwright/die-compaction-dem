@echo off
rem Sync this folder with the GitHub repo and refresh the Python environment.
rem Usage: double-click update.bat, or run it from a command prompt.
setlocal
cd /d "%~dp0"

git rev-parse --is-inside-work-tree >nul 2>&1
if errorlevel 1 (
  echo This folder is not a git clone. Clone it with:
  echo   git clone https://github.com/josephrwright/die-compaction-dem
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
  echo Creating Python environment in .venv ...
  py -3 -m venv .venv 2>nul || python -m venv .venv || goto :fail
)
".venv\Scripts\python.exe" -m pip install --quiet --upgrade pip
".venv\Scripts\python.exe" -m pip install --quiet -e ".[dashboard,dev]" || goto :fail
echo Environment ready. Start the dashboard with start.bat
pause
exit /b 0

:fail
echo Update failed.
pause
exit /b 1
