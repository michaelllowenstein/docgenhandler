# DEV slowness: where you add the most value today

13 December 2026 · for Michael · builds on `DEV-SLOWNESS-CHECKLIST.md`, `DEV-SLOWNESS-INVESTIGATION.md` (H1-H5 and the jumpbox steps) and `TIMINGS.md`. Read-only throughout.

## Your angle

The team has been looking at the problem for hours without finding it. That usually means people are looking at **symptoms one at a time**: a slow job, a log line, a busy CPU. Nobody has put them **on one timeline** or caught the server **in the act**. Bring exactly those two things, plus one controlled comparison. That is also what makes the result explainable later: you can show the evidence in the order you found it.

Methods are ranked by value per minute. Each has: **why I think so**, **what it involves and where**, and **what to tell the team** for each outcome.

---

## 1. Build one timeline of today (highest value, start here)

**Why.** What is different today is two kinds of work running at once on one DEV stack: batch runs and template updates. If slowness tracks the publishes, it is contention (H1), and every other check is secondary. If it does not track them, you have ruled out the most popular theory with evidence. Teams often skip this because the data sits in three places: job history, publish history and logs.

**What it involves.**
- **Jumpbox PowerShell:** collect output arrival times and publish/deploy log lines (investigation guide, steps 2 and 4). Get the xDashboard job-history export and the publish times from whoever published.
- **WSL on the CloudPC:** put them through `dgh timings`:
  ```
  make timings EVIDENCE=~/work/evidence/today SOURCE=logs DEPLOYS=~/work/evidence/today/deploys.csv
  ```
- Then read the `overlaps` column and the slow jobs' start times against the publishes.

| Outcome | What to say |
|---|---|
| Slow jobs overlap publishes, quiet-window jobs are normal | "The slowdown follows the publishes, not the jobs. When a publish runs, batch slows down, and when it stops, batch recovers. It's contention on shared DEV resources, not a defect in the jobs. The cheap fix is a publish window." |
| No relation to publishes | "Publishes aren't the cause: slow jobs happen with and without them. So it's inside the platform or one template, and the next evidence is what the server is doing during a slow run." |

## 2. Catch the server in the act: thread dumps (most decisive)

**Why.** A thread dump is a snapshot of what every worker thread is doing at that instant. Three dumps 30 s apart during a slow run tell you **where the time goes** directly, instead of guessing from symptoms. This one piece of evidence separates H2, H3 and H4: threads stuck in SQL calls, file writes or memory allocation all look different. It is the Java equivalent of running `top` and attaching `strace` or `gdb` to see where a process is stuck.

**What it involves.**
- **Server:** the platform owner (or you, if you have server access) runs `server javadump <serverName> --include=thread` three times, 30 s apart, while it is slow. It only reads the JVM's state; it does not restart anything. On OpenJ9 it writes `javacore.*.txt` files in the server's output folder.
- **WSL:** copy the files and summarise them:
  ```bash
  # thread states per dump (R=running, CW=waiting on condition, B=blocked on a lock, P=parked)
  for f in javacore*.txt; do echo "$f"; grep -oE 'state:[A-Z]+' "$f" | sort | uniq -c | sort -rn; done
  # the top frame of each thread, counted: what most threads are doing right now
  awk '/^3XMTHREADINFO /{f=1; next} f && /^4XESTACKTRACE/{sub(/.*at /,""); sub(/\(.*/,""); print; f=0}' javacore*.txt \
    | sort | uniq -c | sort -rn | head -20
  ```
- Read the result:
  - many threads in `com/microsoft/sqlserver/jdbc/...` or `java/net/SocketInputStream.socketRead0`: waiting on the database (H3). OpenJ9 writes frames with slashes, and the second frame of a socket read usually names the JDBC driver;
  - many in `java/io/FileOutputStream`, `sun/nio/fs` or SMB I/O: waiting on the share (H4);
  - many `B` (blocked) on the same monitor: lock contention inside the app (H1);
  - few threads busy, with long pauses in the GC log: memory (H2).

**PowerShell, if you stay on the jumpbox:**

```powershell
Select-String -Path .\javacore*.txt -Pattern 'state:[A-Z]+' | ForEach-Object { $_.Matches.Value } | Group-Object | Sort-Object Count -Descending
```

This is the same as `grep -o | sort | uniq -c | sort -rn`. Copying the files to WSL is easier.

| Outcome | What to say |
|---|---|
| Same SQL frames in all three dumps | "Threads are waiting on the repository database, not working. The app is fine; the database is making it wait. Next: see who's blocking (step 3)." |
| Same file-I/O frames | "Threads are waiting to write to the share. Rendering is fast, delivery isn't. Next: the share and antivirus." |
| Threads mostly idle, slowness in bursts | "The server isn't stuck on anything outside itself. It pauses as a whole, which is the signature of garbage collection. Next: GC log and heap size." |

## 3. Look for blocking in the repository database (needs DB read rights)

**Why.** Publishing a template writes to the same repository tables that batch reads, so a publish can hold locks that make batch wait. This is the most common technical mechanism behind H1. It is invisible from the app logs. It only shows up in SQL Server's live view of who is waiting on whom.

**What it involves.**
- **Jumpbox PowerShell:** run `sqlcmd -E` with the DMV query in the investigation guide (step 5), twice, a minute apart, during a slow run. It needs `VIEW SERVER STATE`; otherwise the DBA runs it.
- The Linux equivalent is the same query through `sqlcmd` from mssql-tools, or `ps`/`lsof` thinking applied to SQL sessions: who holds what, and who is waiting.

| Outcome | What to say |
|---|---|
| Batch sessions waiting (`LCK_M_*`) with a publish session at the head | "Here's the chain: the publish holds a lock and the batch sessions queue behind it. That's why batch is slow exactly while templates are published." |
| No blocking during a slow run | "The database isn't the bottleneck, so we can drop that line of investigation." |

## 4. Check the JVM heap and GC (new stack, classic upgrade regression)

**Why.** 23.4 runs on a different JVM (Semeru 21 / OpenJ9) with its own `jvm.options`. Heap settings from the 4.6 JBoss server are easy to leave behind in an upgrade. A default heap then works for light load and collapses under batch volume, which looks like "fine this morning, slow under load". It is cheap to check and easy to explain.

**What it involves.**
- **Jumpbox PowerShell:** `Select-String` over `messages.log` and the GC log (investigation guide, step 4). It finds `OutOfMemoryError`, `JVMDUMP`, hung threads and GC pauses over 500 ms. The Linux equivalent: `grep -E 'OutOfMemoryError|JVMDUMP|CWWKE070[01]W' messages*.log` and `grep -oE 'durationms="[0-9.]+"' verbosegc*.log | awk -F'"' '$2>500' | wc -l`.
- **Platform owner:** `-Xmx` and `-Xgcpolicy` from `jvm.options`, compared with the 4.6 setting.

| Outcome | What to say |
|---|---|
| Long, frequent GC pauses in slow windows, or a small or default heap | "The JVM spends its time collecting memory instead of producing documents, because the heap is smaller than the old server's. That's a configuration gap from the upgrade, and the fix is a planned `jvm.options` change with a restart window." |
| Clean GC | "Memory isn't the problem; the JVM is healthy." |

## 5. One controlled comparison: slow job vs normal job

**Why.** "It's slow" isn't measurable. "Job J200 took 2.2× as long as J100 with the same document count, and all the extra time is in template T014" is. This comparison separates "everything is slower" (the platform) from "one template is slower" (H5) from "documents are fine but the job waits between them" (H3 or H4). Use **existing** runs. Do not submit new jobs to test unless the batch owner agrees.

**What it involves.**
- **WSL:** pick one slow and one normal job of the same template family and similar size from job history, then run:
  ```
  make timings-compare EVIDENCE=... SLOW=<job> FAST=<job> DEPLOYS=...
  ```
- Read the per-template table and the hints (`TIMINGS.md`).

| Outcome | What to say |
|---|---|
| One template's documents are several times slower | "It's not the platform. Documents from template T014 take 4.5× longer, and the others are unchanged. Something in that template's new version (a repeat, an image, a shared resource) is expensive. That's a template defect with a baseline comparison." |
| All documents uniformly slower | "Every document type slowed down by the same factor, so the cause is shared: the server, database or share. That points back to the thread dumps." |
| Normal per document, large gaps | "Documents render at normal speed, but the job sits idle between them. It's waiting on something: database, share or a lock." |

## 6. Rule out the share and antivirus (quick, often forgotten)

**Why.** If rendering is fast but outputs land slowly, the file server is the suspect. Antivirus scanning each new PDF on the share is a frequent hidden cause after a server change, because exclusions configured for the old host don't apply to the new one.

**What it involves.** **Jumpbox PowerShell:** investigation guide steps 2 and 3 (listing speed, backlog, a read timing). The Linux equivalents are `time ls -R`, `find -mmin`, and `time cp file /tmp`. Then ask infra about the AV exclusions.

| Outcome | What to say |
|---|---|
| Slow listings or reads, backlog in Input | "The share itself is slow. Every document has to cross it, so the whole job slows down. It's infrastructure, not xPression." |

---

## How to tell the story when you find it

Keep to this order. It is what makes the finding credible to the team and the client:

1. **Symptom, measured.** "Batch jobs took X, against Y normally, between 13:00 and 15:00 (timings report)."
2. **What we ruled out, with evidence.** "Not memory (clean GC log). Not the share (normal read times)."
3. **The discriminating evidence.** "Three thread dumps show most worker threads waiting in SQL calls, and SQL Server shows them blocked by the publish session."
4. **The cause, in one sentence.** "Template publishes lock repository tables that batch reads, so batch waits while templates are published."
5. **What it means.** "It's an operating issue of the shared DEV environment, not a defect in the upgrade. It will recur whenever we publish during batch, and in TEST and PROD too if they share the setup."
6. **The fix and how we'll prove it.** "A publish window. Verified by rerunning `timings-compare` on a run with no publish."

Label each statement **confirmed** (you saw it) or **inferred** (it fits the pattern). Say "inferred" out loud when it is; it costs nothing and it protects you.

---

## PowerShell for a Linux user

| You'd type in bash | PowerShell on the jumpbox |
|---|---|
| `ls -la`, `find . -type f -mmin -60` | `Get-ChildItem`, `Get-ChildItem -Recurse -File \| Where-Object LastWriteTime -gt (Get-Date).AddMinutes(-60)` |
| `grep -n pat file` / `grep -c` | `Select-String -Path file -Pattern pat` / `(Select-String ...).Count` |
| `tail -f file` / `tail -n 50` | `Get-Content file -Tail 50 -Wait` / `Get-Content file -Tail 50` |
| `sort \| uniq -c \| sort -rn` | `Group-Object \| Sort-Object Count -Descending` |
| `awk '$3 > 500'` | `Where-Object { $_.ms -gt 500 }` (objects, not columns) |
| `time cmd` | `Measure-Command { cmd }` |
| `nc -zv host 1433` | `Test-NetConnection host -Port 1433` |
| `vmstat 5 12`, `iostat` | `Get-Counter '\Processor(_Total)\% Processor Time','\Memory\Available MBytes' -SampleInterval 5 -MaxSamples 12` |
| `> out.csv` | `\| Export-Csv out.csv -NoTypeInformation` |
| `\| tee file` | `\| Tee-Object file` |
| `$VAR`, `export VAR=x` | `$Var = 'x'` (session only), `$env:VAR = 'x'` |
| `cmd1; cmd2` / `cmd1 && cmd2` | same in PowerShell 7; in Windows PowerShell 5.1 use `;` and check `$?` |

**Key difference:** PowerShell pipes **objects**, not text. Filter on properties (`Where-Object LastWriteTime -gt ...`), not columns. Use `| Format-List *` to see every property of an object; it's the equivalent of inspecting the full record.

**Mixing worlds.** The easiest flow is to collect on the jumpbox into `C:\temp\dev-slow\`, copy that folder to the CloudPC, then analyse in WSL (`/mnt/c/...`) with `grep`, `awk` and `dgh`. If the CloudPC can reach the shares directly (unknown), you can mount one read-only in WSL:

```
sudo mkdir -p /mnt/devlogs && sudo mount -t drvfs '\\DEV-LOG-ALIAS\logs' /mnt/devlogs -o ro
```
