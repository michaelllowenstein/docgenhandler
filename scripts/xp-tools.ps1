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
    # UNC path of the batch Output share (rendered documents). Ask the platform owner; used by xdocs
    Output   = ''
    # extensions treated as text (masked when grabbed); anything else is a document/binary and is never masked
    TextExt  = @('.log','.txt','.xml','.csv','.json','.properties','.out','.err','.trc','.html')
}

# ---------------------------------------------------------------- mailbox
# Pure PowerShell copy (no robocopy): robocopy can fail on \\tsclient with "ERROR 31 ... device not functioning".
# Like `rsync -r --update`: copies new or newer files only, keeps timestamps, never deletes.
function global:_xsync([string]$From, [string]$To) {
    if (-not (Test-Path -LiteralPath $From)) { Write-Warning "not reachable: $From (reconnect RDP with drive redirection)"; return }
    $root = (Get-Item -LiteralPath $From).FullName.TrimEnd('\')
    $n = 0
    Get-ChildItem -LiteralPath $From -Recurse -File -Force | ForEach-Object {
        $rel  = $_.FullName.Substring($root.Length).TrimStart('\','/')
        $dest = Join-Path $To $rel
        $have = Get-Item -LiteralPath $dest -ErrorAction SilentlyContinue
        if (-not $have -or $_.LastWriteTime -gt $have.LastWriteTime) {
            New-Item -ItemType Directory -Force -Path (Split-Path $dest) | Out-Null
            Copy-Item -LiteralPath $_.FullName -Destination $dest -Force
            $n++; "  copied  $rel"
        }
    }
    "$n file(s): $From -> $To"
}
function global:xpull { _xsync "$($XP.Remote)\outbox" $XP.Inbox }
function global:xpush { _xsync $XP.Outbox "$($XP.Remote)\inbox" }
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
    #   -Root <folder> searches another log folder (e.g. the parent xPressionLogs, or a server logs share); -Recurse for subfolders
    param([datetime]$Since = (Get-Date).Date, [datetime]$Until = (Get-Date), [string]$Filter = '*', [int]$Top = 40,
          [string]$Root, [switch]$Recurse)
    $r = if ($Root) { $Root } else { _xroot }
    Get-ChildItem $r -File -Filter $Filter -Recurse:$Recurse -ErrorAction Stop |
        Where-Object { $_.LastWriteTime -ge $Since -and $_.LastWriteTime -le $Until } |
        Sort-Object LastWriteTime -Descending | Select-Object -First $Top LastWriteTime, Length, Name, FullName
}

function global:xfailed {
    # job logs in the window that contain failure signatures, with the first matching line
    #   xfailed                                  today so far
    #   xfailed -Since '2026-12-14 11:20' -Until '2026-12-14 11:40'
    param([datetime]$Since = (Get-Date).Date, [datetime]$Until = (Get-Date), [string]$Filter = '*', [string]$Pattern = $XP.FailPattern,
          [string]$Root, [switch]$Recurse)
    xlogs -Since $Since -Until $Until -Filter $Filter -Top 100000 -Root $Root -Recurse:$Recurse | ForEach-Object {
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
            $isText = $XP.TextExt -contains ([IO.Path]::GetExtension($src).ToLower())
            if (-not $isText -and -not $NoMask) {
                Write-Warning "skipped $(Split-Path $src -Leaf): documents can't be masked. Use xmanifest, or -NoMask only for synthetic or client-approved data"
                continue
            }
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

# ---------------------------------------------------------------- database (read-only, your own Windows login)
# DEV repository per the engagement reference: devsql28,1433 (confirm against the app's <dataSource>). Never use the app's service account.
if (-not $XP.ContainsKey('Sql')) { $XP.Sql = 'devsql28,1433' }
function global:xsql {
    #   xsql "SELECT name FROM sys.databases ORDER BY name"
    #   xsql "SELECT DATABASEPROPERTYEX(DB_NAME(),'Collation') AS c" -Database <xpressionDb>
    param([Parameter(Mandatory)][string]$Query, [string]$Database = 'master', [string]$Server = $XP.Sql)
    if ($Query -notmatch '^\s*(SELECT|WITH)\b' -or $Query -match '(?i)\b(INSERT|UPDATE|DELETE|MERGE|DROP|ALTER|CREATE|TRUNCATE|EXEC|GRANT|INTO)\b') {
        throw 'xsql runs read-only SELECT/WITH queries only' }
    $cn = New-Object System.Data.SqlClient.SqlConnection "Server=$Server;Database=$Database;Integrated Security=SSPI;ApplicationIntent=ReadOnly;Connect Timeout=10"
    $cn.Open()
    try { $cmd = $cn.CreateCommand(); $cmd.CommandText = $Query; $cmd.CommandTimeout = 60
          $t = New-Object System.Data.DataTable; $t.Load($cmd.ExecuteReader()); $t }
    finally { $cn.Close() }
}

# ---------------------------------------------------------------- documents
function global:xdocs {
    # rendered documents on the Output share in a time window (set Output at the top first)
    #   xdocs -Since '2026-12-14 11:20' -Until '2026-12-14 11:40' [-Filter '*.pdf'] [-Root <folder>]
    param([datetime]$Since = (Get-Date).Date, [datetime]$Until = (Get-Date), [string]$Filter = '*', [int]$Top = 200, [string]$Root)
    $r = if ($Root) { $Root } elseif ($XP.Output) { $XP.Output } else { throw 'Output not set: put the Output share UNC path in $XP.Output (or pass -Root)' }
    Get-ChildItem $r -File -Recurse -Filter $Filter -ErrorAction Stop |
        Where-Object { $_.LastWriteTime -ge $Since -and $_.LastWriteTime -le $Until } |
        Sort-Object LastWriteTime -Descending | Select-Object -First $Top LastWriteTime, Length, Name, FullName
}

function global:xmanifest {
    # facts about files WITHOUT their content: time, size, name, SHA-256, and page count for PDFs. Safe to send.
    #   xdocs -Since ... | xmanifest -Label policy-print-2-docs
    param([Parameter(ValueFromPipelineByPropertyName)][Alias('FullName')][string[]]$Path,
          [string]$Label = 'manifest', [switch]$NoPush)
    begin { $rows = New-Object System.Collections.Generic.List[object] }
    process {
        foreach ($p in $Path) {
            $f = Get-Item -LiteralPath $p
            $pages = ''
            if ($f.Extension -ieq '.pdf' -and $f.Length -lt 50MB) {
                $raw = [IO.File]::ReadAllText($f.FullName, [Text.Encoding]::GetEncoding(28591))
                $pages = ([regex]::Matches($raw, '/Type\s*/Page(?!s)')).Count
            }
            $rows.Add([pscustomobject]@{ LastWriteTime = $f.LastWriteTime.ToString('s'); Length = $f.Length; Pages = $pages
                                         Name = $f.Name; SHA256 = (Get-FileHash -LiteralPath $f.FullName -Algorithm SHA256).Hash })
        }
    }
    end {
        $out = Join-Path $XP.Outbox ('{0}-{1}.csv' -f $Label, (Get-Date -Format yyyyMMdd-HHmmss))
        $rows | Export-Csv $out -NoTypeInformation -Encoding UTF8
        "$($rows.Count) file(s) described -> $out (no content; names may contain policy numbers, so check before sending)"
        if (-not $NoPush -and $rows.Count) { xpush }
    }
}

function global:xwindow {
    # one-step: failed logs in a job's window from xDashboard, grabbed and pushed
    #   xwindow '2026-12-14 11:28' '2026-12-14 11:29' -Label policy-print-2
    param([Parameter(Mandatory)][datetime]$Start, [Parameter(Mandatory)][datetime]$End, [string]$Label = 'job',
          [int]$PadMinutes = 2, [switch]$All, [switch]$NoMask, [switch]$NoPush, [string]$Root, [switch]$Recurse)
    $s = $Start.AddMinutes(-$PadMinutes); $e = $End.AddMinutes($PadMinutes)
    $files = if ($All) { xlogs -Since $s -Until $e -Top 100000 -Root $Root -Recurse:$Recurse } else { xfailed -Since $s -Until $e -Root $Root -Recurse:$Recurse }
    $files | Format-Table -AutoSize LastWriteTime, Name, Hits, First | Out-String -Width 220 | Write-Host
    if ($files) { $files | xgrab -Label $Label -NoMask:$NoMask -NoPush:$NoPush } else { "no $(if ($All) {'logs'} else {'failing logs'}) between $s and $e; try -All or a wider -PadMinutes" }
}

# ---------------------------------------------------------------- environment snapshot (read-only)
function global:_xport([string]$h, [int]$p, [int]$ms = 2000) {
    # TCP reachability with a short timeout (Test-NetConnection waits ~20 s on a closed port)
    $c = New-Object Net.Sockets.TcpClient
    try { $ok = $c.BeginConnect($h, $p, $null, $null).AsyncWaitHandle.WaitOne($ms) -and $c.Connected; $ok } catch { $false } finally { $c.Close() }
}
function global:xsnapshot {
    # One report of what this jumpbox can see, for diagnosis. Reads only; writes C:\work\outbox\snapshot-<stamp>\
    #   xsnapshot            (then it xpushes)      xsnapshot -NoPush      xsnapshot -NoSql
    param([switch]$NoPush, [switch]$NoSql, [string[]]$ExtraHosts = @())
    $stamp = Get-Date -Format yyyyMMdd-HHmmss
    $dir = Join-Path $XP.Outbox "snapshot-$stamp"; New-Item -ItemType Directory -Force $dir | Out-Null
    $lines = New-Object System.Collections.Generic.List[string]
    function S([string]$title, [scriptblock]$body) {
        $lines.Add(''); $lines.Add("== $title")
        try { (& $body 2>&1 | Out-String -Width 200).TrimEnd() -split "`r?`n" | ForEach-Object { $lines.Add($_) } }
        catch { $lines.Add("  (failed: $($_.Exception.Message))") }
    }
    $lines.Add("xsnapshot $stamp  (read-only; user name masked as <me>)")

    S 'machine' {
        "host        $env:COMPUTERNAME"
        "domain      $env:USERDNSDOMAIN"
        "os          $(try { (Get-CimInstance Win32_OperatingSystem -ErrorAction Stop).Caption } catch { [Environment]::OSVersion.VersionString })"
        "powershell  $($PSVersionTable.PSVersion)  edition $($PSVersionTable.PSEdition)"
        "exec policy $(Get-ExecutionPolicy -Scope CurrentUser) (CurrentUser)  $(Get-ExecutionPolicy) (effective)"
        "profile     $PROFILE  exists=$(Test-Path $PROFILE)"
        "time        $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')  tz $([TimeZoneInfo]::Local.Id)"
        "culture     $((Get-Culture).Name)"
    }
    S 'disks' { Get-PSDrive -PSProvider FileSystem | Select-Object Name, @{n='FreeGB';e={[math]::Round($_.Free/1GB,1)}}, @{n='UsedGB';e={[math]::Round($_.Used/1GB,1)}}, Root | Format-Table -AutoSize }
    S 'tools on PATH' {
        foreach ($t in 'git','python','py','java','sqlcmd','ssms','ssh','scp','robocopy','curl.exe','7z','code','notepad++') {
            $c = Get-Command $t -ErrorAction SilentlyContinue | Select-Object -First 1
            '{0,-10} {1}' -f $t, $(if ($c) { $c.Source } else { '-' })
        }
        "ActiveDirectory module: $([bool](Get-Module -ListAvailable ActiveDirectory))"
        "SqlServer module:       $([bool](Get-Module -ListAvailable SqlServer))"
    }
    S 'xPression-related AD groups (direct and nested)' {
        [Security.Principal.WindowsIdentity]::GetCurrent().Groups |
            ForEach-Object { try { $_.Translate([Security.Principal.NTAccount]).Value } catch { } } |
            Where-Object { $_ -match '(?i)xpress|xdash|xdev|xrespon|xadmin|xdesign|xrevise|docgen|sql' } | Sort-Object
    }
    S 'C:\work (names only)' {
        Get-ChildItem C:\work -Recurse -Depth 2 -ErrorAction SilentlyContinue |
            Select-Object @{n='Path';e={$_.FullName}}, Length, LastWriteTime | Format-Table -AutoSize
    }
    S 'xp-tools settings' {
        $XP.GetEnumerator() | Where-Object Name -ne 'Apps' | Sort-Object Name | ForEach-Object { '{0,-14} {1}' -f $_.Name, ($_.Value -join '; ') }
        "xpull uses   $(if ((Get-Command xpull -ErrorAction SilentlyContinue).Definition -match '_xsync') { '_xsync (ok)' } else { 'OLD definition' })"
    }
    S 'CloudPC drive (RDP)' {
        foreach ($p in "$($XP.Remote)", "$($XP.Remote)\inbox", "$($XP.Remote)\outbox") { '{0,-6} {1}' -f (Test-Path $p), $p }
    }
    S 'network reachability (TCP, 2 s timeout)' {
        $sqlHost, $sqlPort = ($XP.Sql -split ',') + '1433' | Select-Object -First 2
        $targets = @("$($XP.Host):$($XP.Port)", "$($XP.Host):443", "$($sqlHost):$sqlPort") + $ExtraHosts
        foreach ($t in $targets) {
            $h, $p = $t -split ':'; if (-not $p) { $p = 443 }
            '{0,-6} {1}:{2}' -f (_xport $h ([int]$p)), $h, $p
        }
    }
    S 'web apps (HTTP status only, no login)' {
        if ($PSVersionTable.PSEdition -eq 'Desktop') { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 }
        foreach ($k in $XP.Apps.Keys | Sort-Object) {
            $u = "https://$($XP.Host):$($XP.Port)$($XP.Apps[$k])/"
            try { $r = Invoke-WebRequest $u -UseBasicParsing -Method Head -MaximumRedirection 0 -TimeoutSec 10 -ErrorAction Stop; $code = [int]$r.StatusCode }
            catch { $code = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 'ERR ' + $_.Exception.Message.Split("`n")[0] } }
            '{0,-10} {1,-6} {2}' -f $k, $code, $u
        }
    }
    S 'log shares' {
        foreach ($p in $XP.LogCandidates) { '{0,-6} {1}' -f (Test-Path $p -ErrorAction SilentlyContinue), $p }
        if (-not $XP.JobLogs) { xlogroot | Out-Null }
        if ($XP.JobLogs) {
            "JobLogs: $($XP.JobLogs)"
            "newest 15 job logs (names only):"
            Get-ChildItem $XP.JobLogs -File -ErrorAction Stop | Sort-Object LastWriteTime -Descending | Select-Object -First 15 LastWriteTime, Length, Name | Format-Table -AutoSize
            $f = @(xfailed -Since (Get-Date).Date.AddDays(-1))
            "logs since yesterday with failure lines: $($f.Count)"
            $f | Select-Object -First 15 LastWriteTime, Hits, Name | Format-Table -AutoSize
        }
        if ($XP.Output) { "Output share: $($XP.Output)  reachable=$(Test-Path $XP.Output)" } else { 'Output share: not set ($XP.Output)' }
    }
    if (-not $NoSql) {
        S "SQL Server $($XP.Sql) (read-only, Windows login)" {
            xsql "SELECT SERVERPROPERTY('ProductVersion') AS version, SERVERPROPERTY('Edition') AS edition, SERVERPROPERTY('Collation') AS server_collation" | Format-List
            xsql "SELECT name, collation_name, state_desc FROM sys.databases ORDER BY name" | Format-Table -AutoSize
        }
    }

    $me = if ($env:USERNAME) { [regex]::Escape($env:USERNAME) } else { $null }
    $text = ($lines | ForEach-Object { $l = _xmask $_; if ($me) { $l -replace "(?i)$me", '<me>' } else { $l } }) -join "`r`n"
    $out = Join-Path $dir 'snapshot.txt'
    Set-Content -Path $out -Value $text -Encoding UTF8
    $text
    ''
    "written: $out  (check it before it leaves; it holds host names and file names, no file contents)"
    if (-not $NoPush) { xpush }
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
                    (-All every log; -Root <folder> [-Recurse] other log folders)
database   xsql "<SELECT ...>" [-Database <db>]      read-only query as your Windows login (devsql28 by default)
documents  xdocs  [-Since] [-Until] [-Filter]        rendered documents on the Output share
           xdocs ... | xmanifest -Label <name>       time/size/pages/SHA-256 only (no content) -> CloudPC
           xdocs ... | xgrab -NoMask -Label <name>   the documents themselves: synthetic/approved data ONLY
snapshot   xsnapshot [-NoPush] [-NoSql] [-ExtraHosts h:port]  read-only report of what this jumpbox sees -> CloudPC
example    xwindow '2026-12-14 11:28' '2026-12-14 11:29' -Label policy-print-2
'@
}
