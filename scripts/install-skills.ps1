# MUIOGO-AI skills installer for Windows.
#
#   powershell -ExecutionPolicy Bypass -File .\scripts\install-skills.ps1 --tool claude
#   (options: powershell -ExecutionPolicy Bypass -File .\scripts\install-skills.ps1 --help)
#
# This file only finds a Python and hands over to scripts\install_skills.py, where the whole
# of the skills installer lives. macOS and Linux run the same install_skills.py through
# scripts/install-skills.sh.
#
# Errors are handled explicitly below, not with $ErrorActionPreference = "Stop": in Windows
# PowerShell 5.1 that setting turns any line a program writes to stderr into a fatal error.
$Target = Join-Path $PSScriptRoot "install_skills.py"

# 1. A real Python 3.8 or newer. The Microsoft Store "python" placeholder is skipped: it is
#    on PATH but only opens the Store, so it fails this version check.
foreach ($py in @("py", "python", "python3")) {
    if (Get-Command $py -ErrorAction SilentlyContinue) {
        & $py -c "import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)" 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) {
            & $py $Target @args
            exit $LASTEXITCODE
        }
    }
}

# 2. Otherwise uv's own Python; uv is installed first if it is missing.
$UvDirs = "$env:USERPROFILE\.local\bin;$env:USERPROFILE\.cargo\bin"
$env:MUIOGO_AI_USER_PATH = $env:Path
$env:Path = "$UvDirs;$env:Path"
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "==> Installing uv (https://astral.sh/uv), which provides Python"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex" | Out-Null
    $env:Path = "$UvDirs;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Host "ERROR: could not install uv. Install Python 3 (python.org) or uv, then run this again." -ForegroundColor Red
        exit 1
    }
}
& uv run --no-project --python 3.12 python $Target @args
exit $LASTEXITCODE
