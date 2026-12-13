# Timings: per-job and per-document times, slow job vs fast job

13 December 2026 · docgenhandler 1.1.3 · read-only

`dgh timings` turns evidence you have already saved into numbers you can compare. It reads; it never restarts, replays, submits, publishes or moves anything. It writes only to a **new** folder given with `--out` (the make/just targets use `reports/timings-<stamp>`). Use it with `DEV-SLOWNESS-CHECKLIST.md` and `DEV-SLOWNESS-INVESTIGATION.md`.

## 1. What it reads

| Source | Pass | What it uses | Duration of a document |
|---|---|---|---|
| **logs** | `.log` `.txt` `.out` `.gz` files, or a folder of them with `--source logs` | lines with a timestamp (Liberty `[12/13/26, 14:05:01:123 CST]` or ISO) and a job and/or document id | first `start` line to last `complete` line for that document |
| **csv** | a job-history export (xDashboard, or a read-only SQL query saved to CSV) | columns for job, document, template, start, end. Names are detected (`Job ID`, `Start Time`, ...) or set with `--job-col`, `--start-col`, ... | end - start per row |
| **files** | output or archive folder, one subfolder per job (or `--job-regex` on file names) | each file's modification time | gap since the previous file of that job (flagged `estimated`) |

Log line patterns are regexes you can override:
- `--job-regex`, `--doc-regex`, `--template-regex`: group 1 is the value.
- `--start-regex`, `--end-regex`: mark the start and completion lines.

The defaults match `jobId=`, `job id:`, `documentId=`, `record=`, `policy number:`, `template=` and similar. **Check against one real line first** (step 3).

Times are compared as written, with no time-zone conversion. Do not mix evidence from machines on different clocks, and write the zone in your notes.

## 2. What it reports

**Per job** (`jobs`):
- documents;
- start time and wall time;
- documents per minute;
- median (p50), p95 and max seconds per document;
- the longest gap between consecutive documents;
- publish/deploy windows the job overlapped (`--deploys`).

**Slow vs fast** (`compare`): the same metrics side by side with ratios, the median per template, and inferred hints:

| Pattern | Hint |
|---|---|
| slow job overlaps deploys, fast job doesn't | H1 contention |
| one template several times slower per document | H5 single template |
| every document slower (p50 ratio ≥ 1.5) | platform-wide, H1-H4 |
| per-document time normal, long gaps between documents | waiting: H1, H3, H4 (take thread dumps during a gap) |
| slow job just has more documents | compare docs/min, not wall time |

Hints are **inferred** from timings alone. Confirm them with the checklist evidence (GC log, SQL waits, share timings).

## 3. Procedure

Shell: **WSL** on the laptop (`bin/dgh`, `make`, `just`). The same commands work in **PowerShell** on the jumpbox with `.\dgh.cmd`.

**Step 1. Collect evidence into one folder** (read-only copies; never edit the originals):

```
mkdir -p ~/work/evidence/2026-12-13 && cd ~/work/evidence/2026-12-13
cp /mnt/c/temp/dev-slow/*/02-output-times.csv .         # from the jumpbox procedure, step 2
cp /mnt/c/temp/dev-slow/<copied logs>/messages*.log .   # Liberty / batch logs for the window
```

Optional: `deploys.csv`, with one row per publish from xAdmin or Designer history:
```
start,end,label
2026-12-13T14:00:30,2026-12-13T14:05:00,publish T014 v7
```

**Step 2. Check that the evidence is readable:**
```
cd ~/work/docgenhandler
bin/dgh timings jobs ~/work/evidence/2026-12-13/02-output-times.csv
```
**Expect:** `csv: 1 file(s), N events, J job(s), D document(s)` and one row per job.
**If it differs:** `need a job column` means the CSV headers are different. Name them: `--job-col job --end-col end`.

**Step 3. Logs: test the patterns on one line before running on all:**
```
grep -m3 -E 'jobId|documentId' ~/work/evidence/2026-12-13/messages.log
bin/dgh timings jobs ~/work/evidence/2026-12-13 --source logs --since 2026-12-13T12:00:00
```
**Expect:** jobs with document counts that match job history.
**If it differs:**
- `no usable events`: the lines carry ids in another shape. Copy one line (redact any customer value) and set `--job-regex 'Job #(\d+)' --doc-regex 'Record (\w+)'`.
- Everything lands in job `-`: lines have a document id but no job id. Add `--job-regex`.

**Step 4. Per-job table with deploy overlaps:**
```
make timings EVIDENCE=~/work/evidence/2026-12-13 SOURCE=logs DEPLOYS=~/work/evidence/2026-12-13/deploys.csv
# or: just timings ~/work/evidence/2026-12-13 SOURCE=logs DEPLOYS=~/work/evidence/2026-12-13/deploys.csv
```
**Expect:** the table, and `wrote .../reports/timings-<stamp>` holding `documents.csv`, `jobs.csv` and `report.md`.

**Step 5. Slow vs fast**, picking one slow and one normal job of the same template family and similar size:
```
make timings-compare EVIDENCE=~/work/evidence/2026-12-13 SOURCE=logs SLOW=J200 FAST=J100 DEPLOYS=~/work/evidence/2026-12-13/deploys.csv
# or: just timings-compare ~/work/evidence/2026-12-13 J200 J100 SOURCE=logs DEPLOYS=...
```
**Expect:** the metrics table, per-template medians and the hints. Copy the hints into the checklist row for the matching hypothesis, marked **inferred**, and attach `report.md`.

**Step 6. Record it:**
```
bin/dgh log --kind run "DEV slowness timings: slow J200 vs fast J100, hints: <...>; report reports/timings-compare-<stamp>"
```

## 4. Limits

- **Output-folder timings measure arrival, not rendering.** A long gap can be rendering, waiting, or share latency. Use logs or job history to separate them.
- **A job-history CSV with only job rows** (no document column) gives wall time per job, not per-document figures.
- **Evidence may contain policy numbers in document ids.** Keep `reports/` local (it is git-ignored and never synced). Share `report.md` and `jobs.csv`, not `documents.csv`, unless the ids are masked.