@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "ICON_PYTHON="
if exist "..\..\.venv\Scripts\python.exe" set "ICON_PYTHON=..\..\.venv\Scripts\python.exe"
if not defined ICON_PYTHON (
    where python >nul 2>nul
    if not errorlevel 1 set "ICON_PYTHON=python"
)
if not defined ICON_PYTHON (
    where py >nul 2>nul
    if not errorlevel 1 set "ICON_PYTHON=py"
)
if not defined ICON_PYTHON (
    echo [ERROR] Python not found for launcher icon preparation.
    exit /b 1
)

"%ICON_PYTHON%" prepare_icon.py
if errorlevel 1 (
    echo [ERROR] Launcher icon preparation failed.
    exit /b 1
)

where cl >nul 2>nul
if errorlevel 1 (
    for %%E in (Community Professional Enterprise BuildTools) do (
        if exist "C:\Program Files\Microsoft Visual Studio\2022\%%E\VC\Auxiliary\Build\vcvars64.bat" (
            call "C:\Program Files\Microsoft Visual Studio\2022\%%E\VC\Auxiliary\Build\vcvars64.bat" >nul
            goto :check_msvc
        )
        if exist "C:\Program Files (x86)\Microsoft Visual Studio\2022\%%E\VC\Auxiliary\Build\vcvars64.bat" (
            call "C:\Program Files (x86)\Microsoft Visual Studio\2022\%%E\VC\Auxiliary\Build\vcvars64.bat" >nul
            goto :check_msvc
        )
    )
)

:check_msvc
where cl >nul 2>nul
if not errorlevel 1 (
    where link >nul 2>nul
    if not errorlevel 1 (
        where rc >nul 2>nul
        if not errorlevel 1 goto :build_msvc
    )
)

set "CSC_EXE=C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if exist "%CSC_EXE%" goto :build_csc

echo [ERROR] Neither MSVC (cl/link/rc) nor Windows .NET csc.exe was found.
goto :cleanup_failure

:build_msvc
echo [BUILD] Compiling native C launcher with MSVC...
rc /nologo /fo launcher_native.res launcher_native.rc
if errorlevel 1 goto :cleanup_failure

cl /nologo /c /O2 /W4 /MT /DUNICODE /D_UNICODE /TC launcher_native.c /Fo:launcher_native.obj
if errorlevel 1 goto :cleanup_failure

link /nologo launcher_native.obj launcher_native.res user32.lib /SUBSYSTEM:WINDOWS /MACHINE:X64 /OUT:"..\..\Milestone Tracker.exe"
if errorlevel 1 goto :cleanup_failure
goto :verify_out

:build_csc
echo [BUILD] Compiling Windows GUI launcher with built-in csc.exe...
"%CSC_EXE%" /nologo /optimize+ /target:winexe /platform:anycpu /win32icon:launcher_native_compat.ico /out:"..\..\Milestone Tracker.exe" launcher_native.cs
if errorlevel 1 goto :cleanup_failure
goto :verify_out

:verify_out
if not exist "..\..\Milestone Tracker.exe" (
    echo [ERROR] Milestone Tracker.exe was not produced.
    goto :cleanup_failure
)

del /q launcher_native.obj >nul 2>nul
del /q launcher_native.res >nul 2>nul
del /q launcher_native_compat.ico >nul 2>nul
echo [OK] Built ..\..\Milestone Tracker.exe
exit /b 0

:cleanup_failure
del /q launcher_native.obj >nul 2>nul
del /q launcher_native.res >nul 2>nul
del /q launcher_native_compat.ico >nul 2>nul
exit /b 1
