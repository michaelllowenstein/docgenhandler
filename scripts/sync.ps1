# Mirror the repo between this Windows machine and a share or the other machine, without touching data folders.
#   .\scripts\sync.ps1 -To   \\prdxprjmp04\c$\work\docgenhandler          # push this copy
#   .\scripts\sync.ps1 -From \\prdxprjmp04\c$\work\docgenhandler          # pull from there
# Prefer `dgh sync pack/verify/apply` when the two machines do not share a drive: it seals a zip
# with hashes and merges journals. This script is for the case where a share IS reachable.
# Journals (events.jsonl, snapshots.csv) are NOT mirrored here, because a mirror would overwrite
# the other side's entries. After a robocopy, run `dgh sync pack` / `apply` for the journal only,
# or use git if both sides have it.
param([string]$To = "", [string]$From = "", [switch]$WhatIf)
$root = Split-Path -Parent $PSScriptRoot
if (($To -and $From) -or (-not $To -and -not $From)) { throw "give exactly one of -To or -From" }
$src = if ($To) { $root } else { $From }
$dst = if ($To) { $To } else { $root }
$xd = @(".git", ".venv", "__pycache__", "reports", "corpus", "runs", "raw", ".pytest_cache", "dist", "build")
$xf = @("*.pyc", ".env", "*.env", "*secret*", "*.pfx", "*.pem", "*.key", "events.jsonl", "snapshots.csv")
$opts = @("/E", "/XO", "/FFT", "/R:1", "/W:2", "/NP", "/NDL")
if ($WhatIf) { $opts += "/L" }
robocopy $src $dst @opts /XD @xd /XF @xf
# robocopy exit codes 0-7 are success
if ($LASTEXITCODE -ge 8) { exit $LASTEXITCODE } else { exit 0 }
