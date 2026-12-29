# Workflow aliases for dgh in PowerShell (Windows PowerShell 5.1 and PowerShell 7).
# Load from your profile with a leading dot, after dgh-profile.ps1:
#   . C:\work\docgenhandler\scripts\dgh-workflow-aliases.ps1
# Every alias in dgh-workflow-aliases.txt becomes a lower-case global function:
#   validatepolicyprintxml corpus\candidate-inputs\T001.xml      runs it
#   validatepolicyprintxml -h                                    the reminder: purpose, workflow, arguments
#   validatepolicyprintxml                                       too few arguments: the reminder, exit 2
#   dghaliases            every alias, grouped by workflow
#   dghaliases batch      only those matching a word (name, workflow, ticket, dgh command)
# Each run prints the dgh command it expands to before running it. $LASTEXITCODE is dgh's exit code.
$global:DgwfRoot   = Split-Path -Parent $PSScriptRoot
$global:DgwfScript = Join-Path $PSScriptRoot 'dgwf.py'

function global:_dgwf {
    $venv = Join-Path $global:DgwfRoot '.venv\Scripts\python.exe'
    if (Test-Path $venv) { & $venv $global:DgwfScript @args }
    elseif (Get-Command py -ErrorAction SilentlyContinue) { & py -3 $global:DgwfScript @args }
    else { & python $global:DgwfScript @args }
}
function global:dghaliases { _dgwf list ($args -join ' ') }

foreach ($line in Get-Content (Join-Path $PSScriptRoot 'dgh-workflow-aliases.txt')) {
    if ($line -match '^([a-z][a-z0-9]*)\|') {
        $n = $Matches[1]
        Set-Item -Path "function:global:$n" -Value ([scriptblock]::Create("_dgwf run $n @args"))
    }
}