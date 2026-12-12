@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title OOTP 27 Milestone Tracker - Standalone Installer Build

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
shift
goto :parse_args
:args_done

echo [1/5] Updating app version (%BUMP_FLAG%)...
"%PYTHON_EXE%" tools\bump_version.py %BUMP_FLAG%
if errorlevel 1 goto :failure

for /f "usebackq delims=" %%V in (`"%PYTHON_EXE%" tools\bump_version.py --print`) do set "APP_VERSION=%%V"

echo [2/5] Running unit tests...
"%PYTHON_EXE%" tests\test_updater.py -v
if errorlevel 1 goto :failure

echo [3/5] Building standalone app bundle with PyInstaller (v%APP_VERSION%)...
if exist "build\milestone_tracker" rmdir /s /q "build\milestone_tracker"
if exist "dist\Milestone Tracker" rmdir /s /q "dist\Milestone Tracker"
"%PYTHON_EXE%" -m PyInstaller --noconfirm --clean tools\installer\milestone_tracker.spec
if errorlevel 1 goto :failure

echo [4/5] Running standalone EXE smoke test...
set "SMOKE_DATA_DIR=%CD%\build\smoke_test_data"
if exist "%SMOKE_DATA_DIR%" rmdir /s /q "%SMOKE_DATA_DIR%"
set "OOTP_TRACKER_DATA_DIR=%SMOKE_DATA_DIR%"
"dist\Milestone Tracker\Milestone Tracker.exe" --smoke-test
set "SMOKE_RC=%ERRORLEVEL%"
set "OOTP_TRACKER_DATA_DIR="
if exist "%SMOKE_DATA_DIR%" rmdir /s /q "%SMOKE_DATA_DIR%"
if not "%SMOKE_RC%"=="0" goto :failure

echo [5/5] Compiling Windows Setup Installer (release\Milestone-Tracker-Setup.exe)...
set "ISCC_EXE="
if exist "C:\Program Files\Inno Setup 6\ISCC.exe" set "ISCC_EXE=C:\Program Files\Inno Setup 6\ISCC.exe"
if exist "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" set "ISCC_EXE=C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC_EXE=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if "%ISCC_EXE%"=="" (
    where iscc >nul 2>nul
    if not errorlevel 1 set "ISCC_EXE=iscc"
)

if "%ISCC_EXE%"=="" (
    echo [ERROR] Inno Setup 6 ISCC.exe not found.
    echo         Install with: winget install -e --id JRSoftware.InnoSetup
    goto :failure
)

if not exist "release" mkdir "release"
"%ISCC_EXE%" "tools\installer\milestone_tracker.iss"
if errorlevel 1 goto :failure

echo.
echo [READY] Standalone installer built successfully:
echo         release\Milestone-Tracker-Setup.exe (v%APP_VERSION%)
echo         Installed app executable: Milestone Tracker.exe
endlocal
exit /b 0

:failure
echo.
echo [FAIL] Standalone installer build failed.
endlocal
exit /b 1
