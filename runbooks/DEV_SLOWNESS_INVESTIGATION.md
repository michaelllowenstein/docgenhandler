# DEV slowness: hypotheses in detail and a pre-meeting jumpbox procedure

13 December 2026 · companion to `DEV-SLOWNESS-CHECKLIST.md` · DEV only · read-only throughout

Hostnames and shares below are the names in the current environment reference. Several of them are still placeholders (`*.example.invalid`). Set the variables in step 0 to the real values before running anything.

**Guardrails.** Nothing here restarts, publishes, submits, replays, moves or deletes. On the shares, files are only listed and read; nothing is written. If a step needs rights you do not have (server RDP, `VIEW SERVER STATE` on SQL Server), stop and give that step to its owner. Do not work around the permission.

---

## Part 1. The hypotheses

Each entry gives the mechanism, what you would see, and what rules it in or out. Status labels: **confirmed** needs direct evidence (log line, counter, DMV row, timing); **inferred** is a pattern without the direct proof.

### H1. Contention between batch runs and template publishes

**Mechanism.** On DEV, one Liberty server, one SQL Server repository and one set of shares serve interactive, batch and Designer/publish at the same time. A publish writes template and resource rows to the repository and invalidates caches. A batch job reads the same templates, renders each document and writes to the Output share. When both run together, they compete for:
- the server's worker threads and CPU;
- repository locks;
- cache reloads.

**Symptoms that point here:**
- Slow windows start and stop with publish activity: a deploy in xAdmin or xDesign, or a burst of "publish" or "deploy" lines in the logs.
- The same job is normal in a quiet window.
- Several template families slow down at once, not one.
- Per-document time grows, or gaps between documents grow, only while publishes run.

**Rules it in:**
- Slow job start and end times overlap publish times, and a fast job of the same template and size ran outside them.
- `dgh timings jobs --deploys` marks the overlap.

**Rules it out:** the job is just as slow with no publish activity anywhere in its window.

**If confirmed:** agree a publish window. No publishes while batch runs on DEV. That is a process change, not a config change.

### H2. JVM heap or GC pressure on the new stack (Semeru 21 / Open Liberty)

**Mechanism.** The 23.4 stack runs on a different JVM (OpenJ9-based Semeru 21) with its own `jvm.options`. If `-Xmx` was not carried over from 4.6, the server may run with a default heap that is too small for batch volumes. It then spends its time in garbage collection: frequent global GCs and long stop-the-world pauses. Rendering large documents or many in parallel makes it worse.

**Symptoms that point here:**
- Slowness grows over the life of a run and affects everything on the server, interactive included.
- Short freezes followed by bursts.
- Memory looks pinned near a ceiling.
- In `messages.log`: `OutOfMemoryError`, `JVMDUMP` lines (OpenJ9 dumps), or hung-thread warnings `CWWKE0701W`.
- In the verbose GC log: global GC cycles close together with long `durationms`.

**Rules it in:**
- GC pauses or global collections cluster in the slow window.
- The heap ceiling in `jvm.options` (or the default) is below what 4.6 used.

**Rules it out:**
- The GC log shows short, infrequent pauses during a slow run.
- Plenty of free heap after each GC.
- No dumps or OOM lines.

**If confirmed:** propose a heap and GC change in `jvm.options` through a ticket and the platform owner. It needs a restart window. Do not change it today.

### H3. SQL Server repository blocking or slow queries

**Mechanism.** xPression reads templates, content items and resources from the repository (`DEV_REPOSITORY`) and may write job and history rows. A publish, a long transaction, a missing index or stale statistics can hold locks. Batch sessions then wait, which shows up as time between documents rather than time spent rendering one. A shared DEV SQL instance with other tenants adds noise.

**Symptoms that point here:**
- Gaps between documents, not uniformly slower rendering.
- Thread dumps with many threads inside JDBC or socket-read frames.
- Waits of type `LCK_M_*` (locks), `PAGEIOLATCH_*` (disk reads) or `ASYNC_NETWORK_IO` (the app is slow to consume results) on the app's sessions.

**Rules it in:**
- `blocking_session_id` is non-zero for xPression sessions during a slow run.
- The head blocker is a publish or another long transaction.

**Rules it out:**
- No blocking and low wait times during the slow run.
- Thread dumps show threads in rendering or I/O frames, not JDBC.

**If confirmed:** the DBA reviews the blocking chain, the indexes and the statistics. Separate publishes from batch (H1). Read-only queries only.

### H4. File share I/O and antivirus

**Mechanism.** Batch reads input from `\\DEV-PFISH\data\Input` and writes output to `Output`; archived inputs move to `Archive`. Watched-folder polling, small-file metadata operations, SMB latency, a nearly full volume, or on-access antivirus scanning each new file can slow every write. Rendering stays fast but the job waits on the share. Large PDFs or many small files make it worse.

**Symptoms that point here:**
- Gaps between output files with normal render time per document.
- Backlog in Input, or files that do not move to Archive.
- Output files appearing slowly or in bursts.
- Slow directory listings on the share.
- Thread dumps in file-write or native I/O frames.
- High disk queue on the file server, or AV processes busy on it.

**Rules it in:**
- Listing or reading files on the shares is slow, compared with a local disk and with an earlier baseline.
- Output modification times show regular stalls.
- The infra team confirms there are no AV exclusions on the shares.

**Rules it out:**
- Share listing and reads are fast.
- Input flows to Archive promptly.
- Output files arrive at an even pace.

**If confirmed:** infra adds AV exclusions or fixes share capacity.

### H5. A single template (or shared resource) is expensive

**Mechanism.** A template change introduced costly logic: a repeat over a large data group, nested conditionals evaluated per row, a heavy XPath, or a large image, font or embedded resource. Every document of that type takes longer. If a shared resource (font, image, style) changed, every template that uses it slows down. That can look like H1, but it persists outside publish windows.

**Symptoms that point here:**
- Only one document type, or the templates sharing one resource, are slow.
- Per-document time is high and steady, not bursty.
- Slowness started with a specific template version.
- Interactive preview of that template is also slow.

**Rules it in:**
- Per-template timings show one template several times slower than the others in the same job.
- The previous version or the 4.6 baseline renders the same input faster.

**Rules it out:** all templates slow down in proportion.

**If confirmed:** log a defect against that template with the version, the input record, and slow-vs-baseline timings. Fix it in the template, not the platform.

### Telling them apart at a glance

| What you see | Most likely |
|---|---|
| Slow only while publishes run | H1 |
| Gets worse over the run, everything slow, freezes | H2 |
| Normal render time, long waits between documents, JDBC frames | H3 |
| Normal render time, waits on writes, Input/Archive backlog, I/O frames | H4 |
| One document type slow, steady, any time | H5 |

---

## Part 2. Pre-meeting procedure on the jumpbox (about 30 to 40 minutes)

Shell for every command: **Windows PowerShell on the jumpbox** (`DESIGNER-JUMPBOX`), unless marked otherwise. Nothing writes outside `C:\temp\dev-slow\`.

### Step 0. Set variables and a local evidence folder (1 min)

```powershell
$App     = 'dev-app.example.invalid'       # direct Liberty host (env reference; confirm)
$Batch   = 'dev-batch.example.invalid'
$Db      = 'dev-db.example.invalid'        # SQL Server, port 1433
$Pfish   = '\\DEV-PFISH\data'
$Logs    = '\\DEV-LOG-ALIAS\logs'
$Since   = (Get-Date).Date.AddHours(6)     # start of today's window; adjust
$Ev      = "C:\temp\dev-slow\$(Get-Date -Format yyyyMMdd-HHmm)"
New-Item -ItemType Directory -Force $Ev | Out-Null; $Ev
```
**Expect:** the evidence folder path is printed. If any name is still `example.invalid`, replace it from the client environment reference first.

### Step 1. Reachability baseline (2 min)

```powershell
& { foreach ($t in @(@($App,9443), @($Batch,443), @($Db,1433))) {
  $r = Test-NetConnection $t[0] -Port $t[1] -WarningAction SilentlyContinue
  '{0}:{1} tcp={2} ping_ms={3}' -f $t[0], $t[1], $r.TcpTestSucceeded, $r.PingReplyDetails.RoundtripTime
} } | Tee-Object "$Ev\01-reach.txt"
Measure-Command { Get-ChildItem $Pfish -ErrorAction Stop | Out-Null } | Select-Object TotalMilliseconds
```
**Expect:** `tcp=True` for all three; the share root lists in well under 1 s.
**If it differs:**
- `tcp=False`: a network path or permission problem from the jumpbox, not necessarily the slowness. Note it and continue with what you can reach.
- A share listing over 2 s points toward H4. Repeat it twice to rule out a cold cache.

### Step 2. Share state and pace: H4, and input for H1 (5 min)

```powershell
& { foreach ($f in 'Input','Archive','Output') {
  $p = Join-Path $Pfish $f
  $t = Measure-Command { $items = Get-ChildItem $p -File -Recurse -ErrorAction SilentlyContinue }
  $new = $items | Where-Object LastWriteTime -ge $Since
  '{0,-8} files={1,6} today={2,6} oldest_today={3} newest={4} list_ms={5:N0}' -f $f, $items.Count, $new.Count,
    ($new | Sort-Object LastWriteTime | Select-Object -First 1).LastWriteTime,
    ($items | Sort-Object LastWriteTime | Select-Object -Last 1).LastWriteTime, $t.TotalMilliseconds
} } | Tee-Object "$Ev\02-shares.txt"

# Input files waiting longer than 10 minutes (stuck or backlog)
Get-ChildItem (Join-Path $Pfish 'Input') -File -Recurse -ErrorAction SilentlyContinue |
  Where-Object LastWriteTime -lt (Get-Date).AddMinutes(-10) |
  Select-Object FullName, Length, LastWriteTime | Export-Csv "$Ev\02-input-waiting.csv" -NoTypeInformation

# Output arrival times today, for the timings tool (names and times only, no content)
Get-ChildItem (Join-Path $Pfish 'Output') -File -Recurse -ErrorAction SilentlyContinue |
  Where-Object LastWriteTime -ge $Since |
  Select-Object @{n='job';e={$_.Directory.Name}}, @{n='doc';e={$_.BaseName}}, @{n='end';e={$_.LastWriteTime.ToString('s')}}, Length |
  Export-Csv "$Ev\02-output-times.csv" -NoTypeInformation
```
**Expect:**
- Input holds few or no files older than 10 minutes.
- Archive's newest file is recent while batch runs.
- Each folder lists in about 1 s or less.

**If it differs:**
- Input files are waiting: check the watched-folder trigger and the job history **before** anyone touches them. Do not move or rename them.
- Listings take several seconds, or Output arrivals in `02-output-times.csv` come in bursts with long gaps: lean toward H4. Note the gap times for step 5.

### Step 3. Read timing from the share: H4 (2 min)

Reads one recent output file to local temp. It writes nothing on the share.

```powershell
$f = Get-ChildItem (Join-Path $Pfish 'Output') -File -Recurse -ErrorAction SilentlyContinue |
     Sort-Object LastWriteTime | Select-Object -Last 1
$t = Measure-Command { Copy-Item $f.FullName "$env:TEMP\dgh-readtest.bin" -Force }
'{0} bytes in {1:N0} ms = {2:N1} MB/s' -f $f.Length, $t.TotalMilliseconds, (($f.Length/1MB)/($t.TotalSeconds+1e-9)) |
  Tee-Object "$Ev\03-read.txt"
Remove-Item "$env:TEMP\dgh-readtest.bin"
```
**Expect:** tens of MB/s on the LAN; small files in under about 200 ms.
**If it differs:** single-digit MB/s, or seconds for a small file, while the network in step 1 is fine. That points to the file server or AV (H4). Repeat once.

The output file may contain customer data. It is only read to `%TEMP%` and deleted. Do not open it.

### Step 4. Liberty logs: H2 and H1 signals (8 min)

```powershell
Get-ChildItem $Logs -Recurse -File -Include messages*.log,console*.log,verbosegc*,*gc*.log -ErrorAction SilentlyContinue |
  Where-Object LastWriteTime -ge $Since | Select-Object FullName, Length, LastWriteTime |
  Tee-Object -Variable LogFiles | Format-Table -AutoSize

$msg = $LogFiles | Where-Object { (Split-Path $_.FullName -Leaf) -match 'messages|console' } | ForEach-Object FullName
Select-String -Path $msg -Pattern 'OutOfMemoryError','JVMDUMP','CWWKE0701W','CWWKE0700W','java\.lang\.\w+Error' |
  Select-Object Filename, LineNumber, Line | Export-Csv "$Ev\04-jvm-signals.csv" -NoTypeInformation
Select-String -Path $msg -Pattern '(?i)publish|deploy|import.*template|CWWKZ000[13]I' |
  Select-Object Filename, LineNumber, Line | Export-Csv "$Ev\04-publish-lines.csv" -NoTypeInformation
(Import-Csv "$Ev\04-jvm-signals.csv").Count; (Import-Csv "$Ev\04-publish-lines.csv").Count
```

OpenJ9 verbose GC (XML) pauses over 500 ms, if a GC log is present:

```powershell
$gc = $LogFiles | Where-Object { (Split-Path $_.FullName -Leaf) -match 'gc' } | ForEach-Object FullName
Select-String -Path $gc -Pattern 'durationms="(\d+(\.\d+)?)"' | ForEach-Object {
  $ms = [double]$_.Matches[0].Groups[1].Value; if ($ms -ge 500) { [pscustomobject]@{File=$_.Filename; Line=$_.LineNumber; ms=$ms} }
} | Export-Csv "$Ev\04-gc-long-pauses.csv" -NoTypeInformation
(Import-Csv "$Ev\04-gc-long-pauses.csv" -ErrorAction SilentlyContinue).Count
```

**Expect:**
- Zero JVM signals.
- No (or very few) GC pauses over 500 ms.
- Publish lines only at the times the team says they published.

**If it differs:**
- OOM, JVMDUMP or long GC pauses clustered in the slow window: **H2 ruled in**. Ask the platform owner for `jvm.options` (`-Xmx`, `-Xgcpolicy`) and the 4.6 heap setting for comparison.
- `CWWKE0701W` hung-thread warnings: open the lines. The stack below them names the layer: JDBC means H3, file I/O means H4.
- No GC log found: verbose GC may not be enabled. Note it as **unknown**; do not enable it today.
- Publish lines cluster at the slow times: H1. Carry the times to step 6.

### Step 5. Repository blocking: H3 (5 min, needs rights)

Shell: **PowerShell** with `sqlcmd` using Windows authentication (no passwords on the command line). It needs `VIEW SERVER STATE`. Without it, hand this query to the DBA and ask them to run it during a slow period.

```powershell
$q = @"
SELECT r.session_id, r.blocking_session_id, r.status, r.wait_type, r.wait_time AS wait_ms,
       r.total_elapsed_time AS elapsed_ms, DB_NAME(r.database_id) AS db, s.program_name, s.host_name,
       LEFT(t.text, 200) AS sql_text
FROM sys.dm_exec_requests r
JOIN sys.dm_exec_sessions s ON s.session_id = r.session_id
CROSS APPLY sys.dm_exec_sql_text(r.sql_handle) t
WHERE s.is_user_process = 1 AND r.session_id <> @@SPID
ORDER BY r.blocking_session_id DESC, r.wait_time DESC;
"@
sqlcmd -S "$Db,1433" -E -d master -Q $q -W -s "," -o "$Ev\05-requests.csv"
Get-Content "$Ev\05-requests.csv" -TotalCount 15
```
**Expect:** no rows with a non-zero `blocking_session_id`; waits in the low milliseconds.
**If it differs:**
- Non-zero blockers, or `LCK_M_*` waits on xPression sessions: **H3**. Note the head blocker's `program_name` and SQL text (a publish points to H1 too). Run the query again 2 or 3 times a minute apart to see whether it persists.
- `PAGEIOLATCH_*`: the DB server's disk is slow. That is the DBA's area.
- `Login failed` or `VIEW SERVER STATE permission denied`: stop and hand it to the DBA. Do not use another account.

### Step 6. Line up job times: H1 and H5 (8 min)

Get job history for today from xDashboard (export or screenshot) into `$Ev`. You need, per job: job ID, template, start, end, document count, and one slow and one normal job of the same template and similar size. Ask the team for the publish times (xAdmin or Designer history) and save them as `$Ev\deploys.csv` with columns `start,end,label`.

Then, in **WSL** on the laptop, or in PowerShell on the jumpbox with `dgh.cmd`:

```
dgh timings jobs   <evidence folder>/jobhistory.csv --deploys <evidence folder>/deploys.csv
dgh timings compare <evidence folder>/jobhistory.csv --slow <SLOW_JOB> --fast <FAST_JOB> --deploys <evidence folder>/deploys.csv
```
(`dgh timings` ships in 1.1.3. Until then, compare the start/end columns by hand.)

**Expect:** a per-job table (docs, wall time, docs per minute, median and p95 per document, the largest gap) and inferred hints.
**What the comparison tells you:**
- The slow job overlaps publishes and the fast one doesn't: H1.
- One template is several times slower per document: H5.
- Per-document time is normal but gaps are large: H3 or H4. Check steps 4 and 5 for the same minutes.
- Everything is slower per document: H2 or H1.

### Step 7. Ask for what you cannot see from the jumpbox (2 min)

Send these to the owners before the meeting:
- **Platform owner:** `jvm.options` (heap, GC policy), whether verbose GC is on, and `server javadump <server> --include=thread` taken three times about 30 s apart during a slow run.
- **App server:** CPU, memory and disk queue during a slow run (the `Get-Counter` line in the checklist, run on the server).
- **Infra:** AV exclusions on the PFISH shares and free space on that volume.
- **DBA:** the step 5 query during a slow run, if you couldn't run it.

### Step 8. Fill the checklist (5 min)

Open `DEV-SLOWNESS-CHECKLIST.md`. For each of H1 to H5, write the result, the evidence file in `$Ev`, and whether it is **confirmed**, **inferred** or **unknown**. Bring `$Ev` to the meeting. It contains names and times only, apart from the SQL text column in step 5 (no customer data).