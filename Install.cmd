@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoLogo -NoProfile -File "%~dp0scripts\install.ps1" %*
if errorlevel 1 (
  echo Setup stopped. See the error above or use the manual installation steps.
  pause
  exit /b 1
)
echo Open Event Lens.cmd to start offline.
