# Short commands for daily use in PowerShell (Windows PowerShell 5.1 and PowerShell 7).
# Load from your profile with a leading dot (dot-source), on its own line:
#   . C:\work\docgenhandler\scripts\dgh-profile.ps1
# Every function is global, so it survives being loaded from another script, and is a thin
# wrapper over dgh; type the long form whenever you prefer. `dghwhich` shows what `dgh` runs.
$global:DghRoot = Split-Path -Parent $PSScriptRoot

# Resolve the interpreter once, in the same order as dgh.ps1, but call it directly:
# no second script hop, and the editable-install dgh.exe first because it is the one that works
# when typed by full path.
$global:DghExe = Join-Path $global:DghRoot ".venv\Scripts\dgh.exe"
$global:DghPy  = Join-Path $global:DghRoot ".venv\Scripts\python.exe"
Remove-Item Alias:dgh -Force -ErrorAction SilentlyContinue
function global:dgh {
    if (Test-Path $global:DghExe) { & $global:DghExe @args }
    else {
        $old = $env:PYTHONPATH
        $env:PYTHONPATH = $global:DghRoot + [IO.Path]::PathSeparator + $env:PYTHONPATH
        try {
            if (Test-Path $global:DghPy) { & $global:DghPy -m docgenhandler @args }
            elseif (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m docgenhandler @args }
            else { & python -m docgenhandler @args }
        } finally { $env:PYTHONPATH = $old }
    }
}
function global:dghwhich {
    # Every command named dgh, in the order PowerShell tries them. The first row must be the Function.
    Get-Command dgh -All | Select-Object CommandType, Name, Source, @{n = 'Definition'; e = { ($_.Definition -split "`n")[0].Trim() } } |
        Format-Table -AutoSize | Out-String -Width 200
    "DghRoot = $global:DghRoot"
    "runs    = $(if (Test-Path $global:DghExe) { $global:DghExe } elseif (Test-Path $global:DghPy) { "$global:DghPy -m docgenhandler" } else { 'py -3 / python -m docgenhandler' })"
}
function global:dgcd     { Set-Location $global:DghRoot }
function global:dgday    { dgh today @args }                         # snapshot + dashboard + stand-up
function global:dgv      { dgh pf validate @args }                   # pre-flight one or more files/folders
function global:dgdiff   { dgh pf diff @args }                       # semantic XML diff of two files
function global:dgl      { dgh log @args }                           # journal line
function global:dgcase   { param($Template, $Workflow, $Scenario) dgh matrix add --template $Template --workflow $Workflow --scenario $Scenario --environment DEV }
function global:dgset    { dgh matrix set @args }                    # dgset C0007 pass --baseline ... --evidence ...
function global:dgpend   { dgh matrix list --status PENDING }
function global:dgpack   { dgh sync pack --out (Join-Path $HOME "dgh-sync-latest.zip") }
function global:dgunpack { param($Zip = (Join-Path $HOME "dgh-sync-latest.zip"))
                           dgh sync verify $Zip; if ($LASTEXITCODE -eq 0) { dgh sync apply $Zip $global:DghRoot } }
