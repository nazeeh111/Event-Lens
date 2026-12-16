@echo off
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
if not exist ".runtime" mkdir ".runtime"
set "UV_CACHE_DIR=%CD%\.runtime\cache"
set "UV_PYTHON_INSTALL_DIR=%CD%\.runtime\python"
set "installer=.runtime\uv.exe"
set "py=.runtime\app\Scripts\python.exe"
if "%EVENT_LENS_MANAGED%"=="1" (
    set "UV_MANAGED_PYTHON=1"
    goto bootstrap
)
where uv.exe >nul 2>nul
if not errorlevel 1 (
    set "installer=uv.exe"
    goto runtime
)
:bootstrap
if exist "%installer%" goto runtime
set "arch=x86_64"
set "LENS_SHA=28cbe5d30907a774bfe27a517a39b494ec6f7d3816bda8bbf6f9645490449182"
if /i "%PROCESSOR_ARCHITECTURE%"=="ARM64" (
    set "arch=aarch64"
    set "LENS_SHA=fadb43ba13091f44e1786fc3967e65c7786d86192aa205d718307c649927cfc2"
)
echo Downloading a verified local installer...
curl.exe -fsSL --retry 3 "https://github.com/astral-sh/uv/releases/download/0.9.18/uv-%arch%-pc-windows-msvc.zip" -o ".runtime\uv.zip"
if errorlevel 1 goto failed
powershell.exe -NoLogo -NoProfile -NonInteractive -Command "$ErrorActionPreference='Stop'; if ((Get-FileHash -LiteralPath '.runtime\uv.zip' -Algorithm SHA256).Hash -ne $env:LENS_SHA) { throw 'Installer checksum mismatch' }"
if errorlevel 1 goto failed
tar.exe -xf ".runtime\uv.zip" -C ".runtime"
if errorlevel 1 goto failed
:runtime
if exist "%py%" goto app
"%installer%" venv --python 3.12 ".runtime\app"
if errorlevel 1 goto failed
:app
"%installer%" pip install --python "%py%" ".[desktop]"
if errorlevel 1 goto failed
if /i "%~1"=="-Signal" goto check
"%installer%" pip install --python "%py%" ".[models]"
if errorlevel 1 (
    echo Signal mode installed. Run Install.cmd again to retry model libraries.
    goto check
)
"%py%" -m eventlens setup
if errorlevel 1 echo Some models are unavailable. Retry in Project and models.
:check
"%py%" -m eventlens doctor
if errorlevel 1 goto failed
echo Open Event Lens.cmd to start offline.
exit /b 0
:failed
echo Setup stopped. See the error above or use the manual installation steps.
if not defined CI pause
exit /b 1
