# Jumpbox $PROFILE (prdxprjmp04). Paste into: notepad $PROFILE   (create first: New-Item -ItemType File -Force $PROFILE)
# Loads the toolkits if present; otherwise falls back to a minimal xpull/xpush.
foreach ($f in 'C:\work\docgenhandler\scripts\dgh-profile.ps1', 'C:\work\scripts\jumpbox-profile.ps1', 'C:\work\scripts\xp-tools.ps1') {
    if (Test-Path $f) { . $f }
}

if (-not (Get-Command xpush -ErrorAction SilentlyContinue)) {
    # Plain PowerShell: robocopy fails reading FROM \\tsclient (ERROR 31). New/changed files only; never deletes.
    function global:xpull { Copy-Item \\tsclient\C\work\outbox\* C:\work\inbox\ -Recurse -Force; Get-ChildItem C:\work\inbox | Select-Object LastWriteTime, Length, Name }
    function global:xpush { Copy-Item C:\work\outbox\* \\tsclient\C\work\inbox\ -Recurse -Force; 'pushed' }
}

if (-not (Test-Path \\tsclient\C\work)) {
    Write-Warning 'CloudPC drive not visible (\\tsclient\C\work): reconnect with jumpbox.rdp before xpull/xpush'
}

# dgh must be the profile function. Anything else (a stray dgh.exe or dgh.cmd on PATH) loses arguments
# or runs another copy. `dghwhich` lists every candidate.
$c = Get-Command dgh -ErrorAction SilentlyContinue
if (-not $c -or $c.CommandType -ne 'Function') {
    Write-Warning "dgh is not the profile function (got: $(if ($c) { "$($c.CommandType) $($c.Source)" } else { 'nothing' })). Check C:\work\docgenhandler\scripts\dgh-profile.ps1 exists."
}
