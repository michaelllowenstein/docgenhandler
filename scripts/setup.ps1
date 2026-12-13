# One-time setup on the jumpbox or CloudPC (Windows PowerShell 5.1 or PowerShell 7).
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1                          # online (PyPI)
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Wheels C:\dgh-wheels    # offline, from a wheel folder
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Cert C:\certs\corp-root.pem   # TLS inspection proxy
# Creates .venv in the repo root, installs lxml (and pypdf if available), installs docgenhandler in
# editable mode, then runs dgh doctor and the tests.
#
# Native tools (pip, python) write warnings to stderr. Windows PowerShell 5.1 turns stderr into red
# NativeCommandError records and, with ErrorActionPreference=Stop, aborts the script on a mere
# warning. So every native call goes through Invoke-Native, which prints stderr as plain text and
# decides success from the exit code only.
param([string]$Wheels = "", [string]$Cert = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Invoke-Native {
    param([string]$Label, [string]$Exe, [string[]]$Arguments, [switch]$Optional)
    Write-Host "== $Label" -ForegroundColor Cyan
    $saved = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    $tls = $false
    try {
        & $Exe @Arguments 2>&1 | ForEach-Object {
            $line = "$_"
            if ($line -match "CERTIFICATE_VERIFY_FAILED|SSLError") { $tls = $true }
            Write-Host $line
        }
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $saved
    }
    if ($code -ne 0) {
        if ($tls) {
            Write-Host ""
            Write-Host "TLS verification failed: a corporate proxy is probably inspecting HTTPS." -ForegroundColor Yellow
            Write-Host "Export the corporate root CA to a .pem and rerun with -Cert <path>, or build a wheel folder" -ForegroundColor Yellow
            Write-Host "on a machine that can reach PyPI (scripts/wheels.sh) and rerun with -Wheels <folder>." -ForegroundColor Yellow
        }
        if ($Optional) { Write-Host "   (optional step failed with exit $code; continuing)" -ForegroundColor Yellow }
        else { throw "$Label failed with exit code $code" }
    }
}

if (Get-Command py -ErrorAction SilentlyContinue) { $pyExe = "py"; $pyArgs = @("-3") }
else { $pyExe = "python"; $pyArgs = @() }
Invoke-Native "check Python 3.11+" $pyExe ($pyArgs + @("-c", "import sys; print(sys.version); assert sys.version_info >= (3, 11)"))
if (-not (Test-Path .venv)) { Invoke-Native "create .venv" $pyExe ($pyArgs + @("-m", "venv", ".venv")) }
$vpy = Join-Path $root ".venv\Scripts\python.exe"

$pip = @("-m", "pip", "install", "--disable-pip-version-check")
if ($Cert) { $pip += @("--cert", $Cert) }
if ($Wheels) {
    $src = @("--no-index", "--find-links", $Wheels)
    Invoke-Native "install lxml" $vpy ($pip + $src + @("lxml"))
    Invoke-Native "install pypdf (optional)" $vpy ($pip + $src + @("pypdf")) -Optional
    Invoke-Native "install setuptools (for the editable install)" $vpy ($pip + $src + @("setuptools", "wheel")) -Optional
    Invoke-Native "editable install (optional)" $vpy ($pip + @("--no-index", "--no-deps", "--no-build-isolation", "-e", ".")) -Optional
} else {
    Invoke-Native "upgrade pip (optional)" $vpy ($pip + @("--upgrade", "pip")) -Optional
    Invoke-Native "install lxml" $vpy ($pip + @("lxml>=5"))
    Invoke-Native "install pypdf (optional)" $vpy ($pip + @("pypdf")) -Optional
    Invoke-Native "editable install (optional)" $vpy ($pip + @("--no-deps", "-e", ".")) -Optional
}
# The editable install puts dgh.exe in .venv\Scripts. If it failed, dgh.cmd and dgh.ps1 still work.
# setuptools prints a BuildBackendWarning about editable installs; it is informational.
Invoke-Native "dgh doctor" $vpy @("-m", "docgenhandler", "doctor")
Invoke-Native "test suite" $vpy @("-m", "unittest", "discover", "-s", "tests", "-t", ".")
Write-Host ""
Write-Host "Done. Use .\dgh.cmd (cmd) or .\dgh.ps1 (PowerShell) from $root, or just/make (just guide)." -ForegroundColor Green
Write-Host "Set the mask salt once per user (never commit it):  setx DGH_MASK_SALT <value from the team vault>"
