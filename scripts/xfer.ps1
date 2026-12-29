# Move code and journals between the CloudPC (PowerShell) and the jumpbox. Windows PowerShell 5.1 / 7.
# Load from $PROFILE AFTER dgh-profile.ps1 (and, on the jumpbox, after xp-tools.ps1):
#   . C:\work\docgenhandler\scripts\xfer.ps1
#   dgst     where am I: version, commit, newest zips in inbox/outbox
#   dgup     jumpbox: xpull, then apply the newest dgh-code-*.zip; CPC: git pull (or the zip if no git)
#   dgship   jumpbox: pack this copy (journals, config, edits) to outbox, then xpush to the CPC inbox
$global:XfIn  = 'C:\work\inbox'
$global:XfOut = 'C:\work\outbox'
function global:_xflatest([string]$Dir, [string]$Filter) {
    Get-ChildItem $Dir -Filter $Filter -File -Recurse -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1 }

function global:dgst {
    "root    $global:DghRoot"
    (Select-String __version__ (Join-Path $global:DghRoot 'docgenhandler\__init__.py')).Line
    if ((Test-Path (Join-Path $global:DghRoot '.git')) -and (Get-Command git -ErrorAction SilentlyContinue)) { git -C $global:DghRoot log -1 --format='commit %h %cr  %s' }
    'inbox:';  Get-ChildItem $global:XfIn  -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 3 | ForEach-Object { "  $($_.Name)" }
    'outbox:'; Get-ChildItem $global:XfOut -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 3 | ForEach-Object { "  $($_.Name)" }
}

function global:dgup {
    if ((Test-Path (Join-Path $global:DghRoot '.git')) -and (Get-Command git -ErrorAction SilentlyContinue)) {
        git -C $global:DghRoot pull --ff-only; return }                       # CPC PowerShell copy
    if (Get-Command xpull -ErrorAction SilentlyContinue) { xpull | Select-Object -Last 1 }   # jumpbox
    $z = _xflatest $global:XfIn 'dgh-code-*.zip'
    if (-not $z) { "no dgh-code-*.zip under $global:XfIn (on the CPC WSL run dgup first)"; return }
    dgh sync verify $z.FullName | Out-Null
    if ($LASTEXITCODE) { "zip failed verification: $($z.FullName)"; return }
    $plan = dgh sync plan $z.FullName $global:DghRoot
    $plan
    $changed = $plan | ForEach-Object { if ($_ -match '^\s+changed\s+(engagements/\S+)') { $Matches[1] } }
    if ($changed) {
        $bk = Join-Path $global:DghRoot (".dgh-backup\" + (Get-Date -Format yyyyMMdd-HHmm))
        foreach ($f in $changed) { $src = Join-Path $global:DghRoot $f; $dst = Join-Path $bk $f
            New-Item -ItemType Directory -Force (Split-Path $dst) | Out-Null; Copy-Item $src $dst }
        "backed up engagement files the zip overwrites -> $bk (diff them if you had local edits)"
    }
    dgh sync apply $z.FullName $global:DghRoot | Out-Null
    if (-not $LASTEXITCODE) { "applied $($z.Name)"; dgh doctor | Select-String '^(dgh|release)' }
}

function global:dgship {
    New-Item -ItemType Directory -Force $global:XfOut | Out-Null
    $z = Join-Path $global:XfOut ('dgh-jump-{0}.zip' -f (Get-Date -Format yyyyMMdd-HHmm))
    Push-Location $global:DghRoot; try { dgh sync pack --out $z | Out-Null } finally { Pop-Location }
    if ($LASTEXITCODE) { 'pack failed'; return }
    "packed $z"
    if (Get-Command xpush -ErrorAction SilentlyContinue) { xpush | Select-Object -Last 1; 'on the CPC WSL: dgback' }
}
