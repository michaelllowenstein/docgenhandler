# dgh launcher for PowerShell (jumpbox / CloudPC). Uses .venv if present, else py -3 or python.
$root = $PSScriptRoot
$env:PYTHONPATH = $root + [IO.Path]::PathSeparator + $env:PYTHONPATH
$venv = Join-Path $root ".venv\Scripts\python.exe"
if (Test-Path $venv) { & $venv -m docgenhandler @args }
elseif (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m docgenhandler @args }
else { & python -m docgenhandler @args }
exit $LASTEXITCODE
