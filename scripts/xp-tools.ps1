# xp-tools.ps1: jumpbox shortcuts for xPression DEV work and the CloudPC mailbox. Read-only on servers.
# Load it from your profile (one line):   . C:\work\docgenhandler\scripts\xp-tools.ps1
# Windows PowerShell 5.1 and PowerShell 7. Type `xhelp` for the list.
#
# Nothing here writes to a server, a share or a job. It opens browser pages, lists and reads log files,
# and copies chosen files into C:\work\outbox (masked by default) for xpush to deliver to the CloudPC.

# ---------------------------------------------------------------- settings (edit these once)
$global:XP = @{
    Host     = 'devxpression03.aaalife.com'      # from your xDashboard URL
    Port     = 9443
    # UNC path that reaches the server's D:\Shared\xPression\xPressionLogs\JobLogs. Find it with: xlogroot
    JobLogs  = ''
    # candidates xlogroot tries, in order (add the one the platform owner gives you)
    LogCandidates = @(
        '\\DEV-LOG-ALIAS\logs\xPressionLogs\JobLogs',
        '\\devxpression03\Shared\xPression\xPressionLogs\JobLogs',
        '\\devxpression03.aaalife.com\Shared\xPression\xPressionLogs\JobLogs'
    )
    # context roots; xDesign's web path varies by install: CONFIRM it in the browser and edit here
    Apps     = @{ xadmin = '/xAdmin'; xdash = '/xDashboard'; xresponse = '/xResponse'; xrevise = '/xRevise'; xdesign = '/xDesign' }
    Remote   = '\\tsclient\C\work'               # the CloudPC's C:\work through RDP drive redirection
    Outbox   = 'C:\work\outbox'
    Inbox    = 'C:\work\inbox'
    FailPattern = '(?i)\b(error|exception|fail(ed|ure)?|severe|fatal|abort(ed)?)\b'
}

# ---------------------------------------------------------------- mailbox
function global:xpull { robocopy "$($XP.Remote)\outbox" $XP.Inbox /E /XO /R:1 /W:1 /NP /NJH /NJS /NDL; if ($LASTEXITCODE -lt 8) { $global:LASTEXITCODE = 0 } }
function global:xpush { robocopy $XP.Outbox "$($XP.Remote)\inbox" /E /XO /R:1 /W:1 /NP /NJH /NJS /NDL; if ($LASTEXITCODE -lt 8) { $global:LASTEXITCODE = 0 } }
function global:xbox  { Get-ChildItem $XP.Outbox, $XP.Inbox -Recurse -File -ErrorAction SilentlyContinue |
                        Sort-Object LastWriteTime -Descending | Select-Object -First 30 LastWriteTime, Length, FullName }

# ---------------------------------------------------------------- browser
function global:_xopen([string]$app) {
    $url = 'https://{0}:{1}{2}' -f $XP.Host, $XP.Port, $XP.Apps[$app]
    Start-Process $url; $url
}
function global:xadmin    { _xopen xadmin }
function global:xdash     { _xopen xdash }
function global:xresponse { _xopen xresponse }
function global:xrevise   { _xopen xrevise }
function global:xdesign   { _xopen xdesign }
function global:xapps     { 'xadmin','xdash','xresponse','xdesign' | ForEach-Object { _xopen $_; Start-Sleep -Milliseconds 400 } }

# ---------------------------------------------------------------- logs
function global:xlogroot {
    # find which UNC path reaches JobLogs from this jumpbox, and remember it for this session
    foreach ($p in $XP.LogCandidates) {
        $ok = Test-Path $p -ErrorAction SilentlyContinue
        '{0,-5} {1}' -f $ok, $p
        if ($ok -and -not $XP.JobLogs) { $XP.JobLogs = $p }
    }
    if ($XP.JobLogs) { "JobLogs = $($XP.JobLogs)   (make it permanent: edit JobLogs at the top of xp-tools.ps1)" }
    else { Write-Warning 'none reachable: ask the platform owner for the UNC path of D:\Shared\xPression\xPressionLogs\JobLogs, add it to LogCandidates' }
}
function global:_xroot { if (-not $XP.JobLogs) { xlogroot | Out-Null }; if (-not $XP.JobLogs) { throw 'JobLogs not set; run xlogroot' }; $XP.JobLogs }

function global:xlogs {
    # newest job logs, optionally in a time window:  xlogs  |  xlogs -Since '2026-12-14 11:20' -Until '2026-12-14 11:40'
    param([datetime]$Since = (Get-Date).Date, [datetime]$Until = (Get-Date), [string]$Filter = '*', [int]$Top = 40)
    Get-ChildItem (_xroot) -File -Filter $Filter -ErrorAction Stop |
        Where-Object { $_.LastWriteTime -ge $Since -and $_.LastWriteTime -le $Until } |
        Sort-Object LastWriteTime -Descending | Select-Object -First $Top LastWriteTime, Length, Name, FullName
}

function global:xfailed {
    # job logs in the window that contain failure signatures, with the first matching line
    #   xfailed                                  today so far
    #   xfailed -Since '2026-12-14 11:20' -Until '2026-12-14 11:40'
    param([datetime]$Since = (Get-Date).Date, [datetime]$Until = (Get-Date), [string]$Filter = '*', [string]$Pattern = $XP.FailPattern)
    xlogs -Since $Since -Until $Until -Filter $Filter -Top 100000 | ForEach-Object {
        $hits = Select-String -Path $_.FullName -Pattern $Pattern -ErrorAction SilentlyContinue
        if ($hits) {
            [pscustomobject]@{ LastWriteTime = $_.LastWriteTime; Hits = @($hits).Count; Name = $_.Name
                               First = ($hits | Select-Object -First 1).Line.Trim(); FullName = $_.FullName }
        }
    }
}

function global:xshow {
    # matching lines of one log with context, like grep -n -C2:  xshow Job_Batch123Param.log
    param([Parameter(Mandatory)][string]$Name, [string]$Pattern = $XP.FailPattern, [int]$Context = 2)
    $f = if (Test-Path $Name) { $Name } else { Join-Path (_xroot) $Name }
    Select-String -Path $f -Pattern $Pattern -Context $Context, $Context
}

function global:xtail {
    # follow a log live, like tail -f:  xtail Job_Batch123Param.log
    param([Parameter(Mandatory)][string]$Name, [int]$Lines = 40)
    $f = if (Test-Path $Name) { $Name } else { Join-Path (_xroot) $Name }
    Get-Content $f -Tail $Lines -Wait
}

# ---------------------------------------------------------------- send to the CloudPC
function global:_xmask([string]$text) {
    $text = $text -replace '\b\d{3}-\d{2}-\d{4}\b', '<SSN>'         # SSN shape
    $text = $text -replace '\b\d{9,10}\b', '<NUM>'                   # policy numbers (10 digits) and 9-digit ids
    $text -replace '(?i)[\w.+-]+@[\w-]+\.[\w.]+', '<EMAIL>'
}

function global:xgrab {
    # copy logs into C:\work\outbox\<label>-<stamp>\, masked unless -NoMask, then xpush (unless -NoPush)
    #   xfailed -Since '2026-12-14 11:20' | xgrab -Label policy-print-2
    #   xgrab -Path Job_Batch123Param.log -Label one-job
    param([Parameter(ValueFromPipelineByPropertyName)][Alias('FullName')][string[]]$Path,
          [string]$Label = 'logs', [switch]$NoMask, [switch]$NoPush)
    begin { $dest = Join-Path $XP.Outbox ('{0}-{1}' -f $Label, (Get-Date -Format yyyyMMdd-HHmmss))
            New-Item -ItemType Directory -Force $dest | Out-Null; $n = 0 }
    process {
        foreach ($p in $Path) {
            $src = if (Test-Path $p) { $p } else { Join-Path (_xroot) $p }
            $out = Join-Path $dest (Split-Path $src -Leaf)
            if ($NoMask) { Copy-Item $src $out }
            else { Get-Content $src | ForEach-Object { _xmask $_ } | Set-Content $out -Encoding UTF8 }
            $n++
        }
    }
    end {
        $note = if ($NoMask) { 'NOT masked' } else { 'masked: SSN, 9-10 digit numbers, e-mail' }
        "$n file(s) -> $dest ($note)"
        if (-not $NoPush -and $n) { xpush; "pushed: on the CloudPC see C:\work\inbox\$(Split-Path $dest -Leaf)  (WSL: ~/inbox/$(Split-Path $dest -Leaf))" }
    }
}

function global:xwindow {
    # one-step: failed logs in a job's window from xDashboard, grabbed and pushed
    #   xwindow '2026-12-14 11:28' '2026-12-14 11:29' -Label policy-print-2
    param([Parameter(Mandatory)][datetime]$Start, [Parameter(Mandatory)][datetime]$End, [string]$Label = 'job',
          [int]$PadMinutes = 2, [switch]$All, [switch]$NoMask, [switch]$NoPush)
    $s = $Start.AddMinutes(-$PadMinutes); $e = $End.AddMinutes($PadMinutes)
    $files = if ($All) { xlogs -Since $s -Until $e -Top 100000 } else { xfailed -Since $s -Until $e }
    $files | Format-Table -AutoSize LastWriteTime, Name, Hits, First | Out-String -Width 220 | Write-Host
    if ($files) { $files | xgrab -Label $Label -NoMask:$NoMask -NoPush:$NoPush } else { "no $(if ($All) {'logs'} else {'failing logs'}) between $s and $e; try -All or a wider -PadMinutes" }
}

function global:xhelp {
@'
mailbox    xpull            CloudPC outbox -> C:\work\inbox
           xpush            C:\work\outbox -> CloudPC inbox
           xbox             newest files in both boxes
browser    xadmin xdash xresponse xrevise xdesign   open the DEV page;  xapps opens the main four
logs       xlogroot         find the JobLogs UNC path (run once per session if JobLogs is blank)
           xlogs  [-Since] [-Until] [-Filter]        newest job logs (default: today)
           xfailed [-Since] [-Until] [-Pattern]      logs containing error/exception/fail... with first hit
           xshow  <log> [-Pattern] [-Context]        matching lines with context (grep -n -C2)
           xtail  <log>                              follow live (tail -f)
send       xgrab  -Path <log> | ... | xgrab -Label   copy to outbox (masked unless -NoMask), then xpush
           xwindow <start> <end> -Label <name>       failing logs in a job's time window -> masked -> CloudPC
example    xwindow '2026-12-14 11:28' '2026-12-14 11:29' -Label policy-print-2
'@
}
