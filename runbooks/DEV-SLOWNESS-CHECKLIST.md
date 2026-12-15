# DEV slowness: one-page triage checklist

Date ______ · Lead ______ · Time zone ______ · Ticket ______
Environment: **DEV only**. Reference stack (confirm on the box): xPression 23.4 SP1, Open Liberty 25.0.0.12, Semeru JDK 21. Repository `DEV_REPOSITORY`. Shares `\\DEV-PFISH\data\{Input,Archive,Output}`. Logs `\\DEV-LOG-ALIAS\logs`.

**Guardrails.** Everything below is read-only. Do not restart Liberty. Do not replay, resubmit or move batch inputs. Do not publish templates "to test". Before anyone touches a watched folder, check its trigger, job history, Input and Archive state, and prior delivery.

## 1. Scope the symptom (5 min)
| Question | Answer |
|---|---|
| What is slow? ☐ interactive (xResponse) ☐ batch ☐ Designer / publish | |
| Which template(s) / job(s)? Since when (time + TZ)? | |
| Started with today's template updates? Shared fonts, images or resources changed? | |
| Slow job ID + start/end | |
| Normal job ID + start/end (same template family if possible) | |
| Docs per job, slow vs normal | |

## 2. Hypotheses: run the discriminating check, then tick
| # | Hypothesis | Discriminating check (read-only) | Result | ☐ Ruled in / ☐ out |
|---|---|---|---|---|
| H1 | **Batch ↔ deploy contention** | Line up job start/end times with publish times (xAdmin history). `dgh timings jobs` (see runbook) gives per-job timings and the overlap with deploy windows. Is it fast while batch is idle? | | |
| H2 | **JVM heap / GC** | Liberty `messages.log` / `console.log`: `OutOfMemory`, `CWWKE`, hung-thread `CWWKE0701W`. In verbose GC, look for pauses over 1 s and back-to-back full GCs. Compare `-Xmx` in `jvm.options` with what 4.6 used. Heap at default? | | |
| H3 | **SQL Server blocking** | DBA: `sys.dm_exec_requests` where `blocking_session_id <> 0`, plus wait types (`LCK_M_*`, `PAGEIOLATCH_*`) during a slow run. Does it line up with a publish? | | |
| H4 | **Share I/O / antivirus** | Backlog in Input, files not moving to Archive, Output growing slowly. Time a 50 MB copy to the share from the server. AV exclusions on the Input, Archive and Output shares? | | |
| H5 | **Single template** | Only one document type slow? `dgh timings compare` per template. New repeat or conditional, large image or font? | | |

## 3. Evidence to capture during a slow run (server, read-only)
☐ Counters, 1 minute (PowerShell on the app server):
`Get-Counter '\Processor(_Total)\% Processor Time','\Memory\Available MBytes','\PhysicalDisk(_Total)\Avg. Disk Queue Length' -SampleInterval 5 -MaxSamples 12 | Export-Counter C:\temp\dgh-perf.blg`
☐ Thread dumps ×3, about 30 s apart: `server javadump <serverName> --include=thread`. Same JDBC frame = H3. File I/O frame = H4. GC or alloc = H2.
☐ `messages.log` plus the GC log for the window (copy, don't tail-and-edit)
☐ Job history export or log lines for the slow job and the normal job, saved to `evidence/` for `dgh timings`
☐ Publish/deploy times for the window

## 4. Decide
| Finding | Next step (with owner approval) |
|---|---|
| H1 confirmed | Pause publishes while batch runs; agree a deploy window |
| H2 confirmed | Proposal: `-Xmx`/GC policy change in `jvm.options`. Needs a ticket, the platform owner and a restart window |
| H3 confirmed | DBA: blocking chain and index/locking review; separate publish from batch |
| H4 confirmed | AV exclusions or share capacity, through infra |
| H5 confirmed | Defect on that template; compare with the 4.6 baseline output |

Root cause: ________________ · Confidence: ☐ confirmed ☐ inferred · Owner: ______ · Follow-up ticket: ______
