# zsh-like PowerShell for the jumpbox (Windows PowerShell 5.1 and PowerShell 7).
# Load it from your profile (one line), after dgh-profile.ps1:
#   . C:\work\docgenhandler\scripts\dgh-profile.ps1
#   . C:\work\docgenhandler\scripts\jumpbox-profile.ps1
# No secrets in here. Nothing is installed by this file; it only configures the current session.

# ---- line editing like zsh/emacs: Ctrl+A/E/K/U/W, Ctrl+R history search, menu Tab completion
if (Get-Module -ListAvailable PSReadLine) {
    Import-Module PSReadLine
    Set-PSReadLineOption -EditMode Emacs -HistoryNoDuplicates -BellStyle None
    Set-PSReadLineKeyHandler -Key Tab -Function MenuComplete
    Set-PSReadLineKeyHandler -Key UpArrow -Function HistorySearchBackward     # type a prefix, then Up
    Set-PSReadLineKeyHandler -Key DownArrow -Function HistorySearchForward
    try { Set-PSReadLineOption -PredictionSource History } catch { }          # PSReadLine 2.1+ only
}

# ---- GNU tools from Git for Windows, if present: real grep/sed/awk/head/tail/wc/less/diff
# Explicit aliases (not PATH) so Windows find.exe and sort.exe keep working for Windows scripts.
$global:GitUsrBin = @("$env:ProgramFiles\Git\usr\bin", "$env:LOCALAPPDATA\Programs\Git\usr\bin") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if ($global:GitUsrBin) {
    foreach ($t in 'grep', 'sed', 'awk', 'head', 'tail', 'wc', 'less', 'diff', 'cut', 'tr', 'uniq', 'xargs', 'file') {
        $exe = Join-Path $global:GitUsrBin "$t.exe"
        if (Test-Path $exe) { Set-Alias -Name $t -Value $exe -Scope Global -Force }
    }
    # GNU sort/find under other names, so they don't shadow the Windows ones
    Set-Alias -Name gsort -Value (Join-Path $global:GitUsrBin 'sort.exe') -Scope Global -Force
    Set-Alias -Name gfind -Value (Join-Path $global:GitUsrBin 'find.exe') -Scope Global -Force
}

# ---- small zsh habits
function global:ll    { Get-ChildItem -Force @args | Sort-Object LastWriteTime }
function global:which { param([string]$Name) Get-Command $Name -All | Select-Object CommandType, Name, Source }
function global:touch { param([string]$Path) if (Test-Path $Path) { (Get-Item $Path).LastWriteTime = Get-Date } else { New-Item -ItemType File $Path | Out-Null } }
function global:mkcd  { param([string]$Path) New-Item -ItemType Directory -Force $Path | Out-Null; Set-Location $Path }
function global:..    { Set-Location .. }
function global:...   { Set-Location ..\.. }
function global:open  { param([string]$Path = '.') Invoke-Item $Path }          # like xdg-open / open
function global:hist  { param([string]$Pattern = '') Get-Content (Get-PSReadLineOption).HistorySavePath | Select-String $Pattern | Select-Object -Last 40 }
function global:envs  { Get-ChildItem env: | Sort-Object Name }                  # like env | sort

# ---- jump to the places you use (like zsh hash -d / zoxide)
$global:Marks = @{
    w   = 'C:\work'
    dgh = 'C:\work\docgenhandler'
    ev  = 'C:\work\evidence'
    in  = 'C:\work\inbox'
    out = 'C:\work\outbox'
    tmp = 'C:\temp\dev-slow'
}
function global:j { param([string]$Mark)
    if (-not $Mark) { $global:Marks.GetEnumerator() | Sort-Object Name | Format-Table -AutoSize; return }
    if ($global:Marks.ContainsKey($Mark)) { Set-Location $global:Marks[$Mark] } else { Write-Warning "no mark '$Mark'" } }

# ---- the mask salt: typed per session, never stored in a file (same rule as WSL)
function global:dgsalt {
    $s = Read-Host 'DGH_MASK_SALT (from the team vault)' -AsSecureString
    $env:DGH_MASK_SALT = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
    'DGH_MASK_SALT set for this session only'
}

# ---- prompt: user@host path (git branch) like a plain zsh prompt
function global:prompt {
    $branch = ''
    if (Get-Command git -ErrorAction SilentlyContinue) {
        $b = git rev-parse --abbrev-ref HEAD 2>$null
        if ($LASTEXITCODE -eq 0 -and $b) { $branch = " ($b)" }
    }
    $path = (Get-Location).Path.Replace($HOME, '~')
    Write-Host "$env:USERNAME@$env:COMPUTERNAME " -NoNewline -ForegroundColor Green
    Write-Host $path -NoNewline -ForegroundColor Cyan
    Write-Host $branch -ForegroundColor Yellow
    return '> '
}
