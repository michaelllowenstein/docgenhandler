# Short commands for daily use in PowerShell. Load from your profile:
#   notepad $PROFILE      then add:   . C:\work\docgenhandler\scripts\dgh-profile.ps1
# Every function is a thin wrapper over dgh; type the long form whenever you prefer.
$global:DghRoot = Split-Path -Parent $PSScriptRoot
function dgh      { & (Join-Path $global:DghRoot "dgh.ps1") @args }
function dgcd     { Set-Location $global:DghRoot }
function dgday    { dgh today @args }                         # snapshot + dashboard + stand-up
function dgv      { dgh pf validate @args }                   # pre-flight one or more files/folders
function dgdiff   { dgh pf diff @args }                       # semantic XML diff of two files
function dgl      { dgh log @args }                           # journal line
function dgcase   { param($Template, $Workflow, $Scenario) dgh matrix add --template $Template --workflow $Workflow --scenario $Scenario --environment DEV }
function dgset    { dgh matrix set @args }                    # dgset C0007 pass --baseline ... --evidence ...
function dgpend   { dgh matrix list --status PENDING }
function dgpack   { dgh sync pack --out (Join-Path $HOME "dgh-sync-latest.zip") }
function dgunpack { param($Zip = (Join-Path $HOME "dgh-sync-latest.zip"))
                    dgh sync verify $Zip; if ($LASTEXITCODE -eq 0) { dgh sync apply $Zip $global:DghRoot } }
