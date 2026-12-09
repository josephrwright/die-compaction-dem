@echo off
rem Sync this folder with the GitHub repo and refresh the Python environment.
rem Your settings in local.cfg are never touched (new settings are appended).
rem Usage: double-click update.bat, or run it from a command prompt.

rem git may replace this file while it runs, and cmd re-reads a running batch file
rem from disk. So run a temporary copy instead; it works on the folder passed to it.
if /i "%~1"=="--from-temp" goto :run
copy /y "%~f0" "%TEMP%\diegen-update.bat" >nul
"%TEMP%\diegen-update.bat" --from-temp "%~dp0"

:run
setlocal
cd /d "%~2"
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

rem Refuse to pull over uncommitted edits to tracked files (local.cfg and cases\ are ignored)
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

rem Re-read settings and helpers: the merge may have changed them
call scripts\find_tools.bat
if defined PYBAD goto :fail
call scripts\ensure_venv.bat --reinstall
if errorlevel 2 goto :nopython
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m diegen.localcfg --sync
echo Environment ready. Start the dashboard with start.bat
pause
exit /b 0

:nopython
echo Could not find Python 3.10 or newer.
echo Set PYTHON in local.cfg to the full path of python.exe, for example
echo   PYTHON=C:\Users\%USERNAME%\AppData\Local\Programs\Python\Python313\python.exe

:fail
echo Update failed.
pause
exit /b 1
