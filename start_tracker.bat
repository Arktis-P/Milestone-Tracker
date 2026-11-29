@echo off
cd /d "%~dp0"
echo [%date% %time%] start_tracker.bat launched >> "%~dp0data\bat_boot.log"
"C:\Users\cwson\AppData\Local\Programs\Python\Python310\python.exe" "%~dp0run.py" %*
if errorlevel 1 pause
