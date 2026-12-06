@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title OOTP 27 Milestone Tracker - Windows Build Gate

set "PYTHON_EXE=python"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"

set "BUMP_FLAG=--build"
:parse_args
if "%~1"=="" goto :args_done
if /i "%~1"=="--major" set "BUMP_FLAG=--major"
if /i "%~1"=="--minor" set "BUMP_FLAG=--minor"
if /i "%~1"=="--patch" set "BUMP_FLAG=--patch"
if /i "%~1"=="--build" set "BUMP_FLAG=--build"
if /i "%~1"=="--no-bump" set "BUMP_FLAG=--sync-only"
if /i "%~1"=="--native" (
    rem Kept for backward compatibility; native launcher is always rebuilt.
)
shift
goto :parse_args
:args_done

echo [1/5] Updating app version (%BUMP_FLAG%)...
"%PYTHON_EXE%" tools\bump_version.py %BUMP_FLAG%
if errorlevel 1 goto :failure

for /f "usebackq delims=" %%V in (`"%PYTHON_EXE%" tools\bump_version.py --print`) do set "APP_VERSION=%%V"

echo [2/5] Checking Python syntax...
"%PYTHON_EXE%" -m py_compile run.py launcher.pyw app\main.py app\updater.py app\launcher_ready.py tools\bump_version.py tests\test_updater.py
if errorlevel 1 goto :failure

echo [3/5] Running unit tests and launcher UI smoke test...
"%PYTHON_EXE%" tests\test_updater.py -v
if errorlevel 1 goto :failure
"%PYTHON_EXE%" launcher.pyw --smoke-test
if errorlevel 1 goto :failure

echo [4/5] Building native launcher (Milestone Tracker.exe, v%APP_VERSION%)...
call "tools\native_launcher\build.cmd"
if errorlevel 1 goto :failure

echo [5/5] Running native launcher self-test...
"Milestone Tracker.exe" --self-test
if errorlevel 1 goto :failure

echo.
echo [READY] Milestone Tracker.exe (v%APP_VERSION%) is built and verified.
echo [READY] External filename stays "Milestone Tracker.exe"; version is applied inside the app.
endlocal
exit /b 0

:failure
echo.
echo [FAIL] Windows build gate failed.
endlocal
exit /b 1
