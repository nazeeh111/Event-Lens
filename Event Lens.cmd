@echo off
setlocal
cd /d "%~dp0"
if not exist ".runtime\app\Scripts\python.exe" call Install.cmd
if errorlevel 1 exit /b 1
".runtime\app\Scripts\python.exe" -m eventlens desktop
if errorlevel 1 pause
