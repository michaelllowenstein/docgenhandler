# One-time setup on the jumpbox or CloudPC (Windows PowerShell 5.1 or 7).
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1            # online: installs lxml from PyPI
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Wheels C:\dgh-wheels   # offline: from a wheel folder
# Creates .venv in the repo root, installs lxml (and pypdf if available), then runs dgh doctor and the tests.
param([string]$Wheels = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if (Get-Command py -ErrorAction SilentlyContinue) { $pyExe = "py"; $pyArgs = @("-3") }
else { $pyExe = "python"; $pyArgs = @() }
& $pyExe @pyArgs -c "import sys; assert sys.version_info >= (3, 11), sys.version"
if ($LASTEXITCODE -ne 0) { throw "Python 3.11+ is required (py -3 --version)" }
if (-not (Test-Path .venv)) { & $pyExe @pyArgs -m venv .venv }
$vpy = Join-Path $root ".venv\Scripts\python.exe"
if ($Wheels) {
    & $vpy -m pip install --no-index --find-links $Wheels lxml
    & $vpy -m pip install --no-index --find-links $Wheels pypdf 2>$null
    & $vpy -m pip install --no-index --find-links $Wheels setuptools wheel 2>$null
    & $vpy -m pip install --no-index --no-deps --no-build-isolation -e . 2>$null
} else {
    & $vpy -m pip install --upgrade pip
    & $vpy -m pip install "lxml>=5"
    & $vpy -m pip install pypdf 2>$null
    & $vpy -m pip install --no-deps -e . 2>$null
}
# The editable install puts dgh.exe in .venv\Scripts; if it failed, the launchers still work.
& $vpy -m docgenhandler doctor
& $vpy -m unittest discover -s tests -t .
Write-Host ""
Write-Host "Done. Use .\dgh.cmd (cmd) or .\dgh.ps1 (PowerShell) from $root"
Write-Host "Set the mask salt once per user (never commit it):  setx DGH_MASK_SALT <value from the team vault>"
