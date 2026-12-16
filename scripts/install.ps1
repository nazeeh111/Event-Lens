param([switch]$Signal)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$root = Join-Path (Get-Location) '.runtime'
New-Item -ItemType Directory -Path $root -Force | Out-Null
$env:UV_CACHE_DIR = Join-Path $root 'cache'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $root 'python'
$uv = Join-Path $root 'uv.exe'
if (Get-Command uv -ErrorAction SilentlyContinue) {
    $uv = (Get-Command uv).Source
} elseif (-not (Test-Path -LiteralPath $uv)) {
    $arch = 'x86_64'
    $hash = '28cbe5d30907a774bfe27a517a39b494ec6f7d3816bda8bbf6f9645490449182'
    if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') {
        $arch = 'aarch64'
        $hash = 'fadb43ba13091f44e1786fc3967e65c7786d86192aa205d718307c649927cfc2'
    }
    $zip = Join-Path $root 'uv.zip'
    Invoke-WebRequest -UseBasicParsing -Uri "https://github.com/astral-sh/uv/releases/download/0.9.18/uv-$arch-pc-windows-msvc.zip" -OutFile $zip
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ne $hash) {
        throw 'uv archive checksum mismatch'
    }
    Expand-Archive -LiteralPath $zip -DestinationPath $root -Force
}
$venv = Join-Path $root 'app'
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $py)) {
    & $uv venv --python 3.12 $venv
    if ($LASTEXITCODE) { throw 'Python setup failed' }
}
& $uv pip install --python $py '.[desktop]'
if ($LASTEXITCODE) { throw 'Desktop installation failed' }
if (-not $Signal) {
    & $uv pip install --python $py '.[models]'
    if ($LASTEXITCODE) {
        Write-Warning 'Signal mode only. Rerun Install.cmd to retry model libraries.'
    } else {
        & $py -m eventlens setup
        if ($LASTEXITCODE) { Write-Warning 'Some models are unavailable. Retry in Project & models.' }
    }
}
& $py -m eventlens doctor
if ($LASTEXITCODE) { throw 'Application check failed' }
