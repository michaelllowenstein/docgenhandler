# 05 Batch intake and log check

**Goal:** know what happened to every file you (or the job owner) put into a DEV batch path before anyone replays anything.

## Before a batch run

Write down, in the matrix row or a `dgh log` line: job definition, unique fixture filename or run ID, input path, expected archive path, expected output and delivery suppression (DEV only). Have the job owner run it if your role is read-only.

```
dgh log --kind run "Batch T014: job POL_PRINT_DEV, file T014_20261214_1012.xml to \\devpfish02\data\<input>, delivery suppressed (confirmed with Larry)"
```

## After the run: reconcile input, archive and output

Mount or map the shares read-only (see the environment reference for paths), then:

```
dgh ops reconcile --input  \\devpfish02\data\<input>   ^
                  --archive \\devpfish02\data\<archive> ^
                  --output  \\devpfish02\data\<output>  ^
                  --glob "*T014*" --key "(T\d{3}_\d{8}_\d{4})"
```

Each key lands in one state:

| State | Meaning | Next step |
|---|---|---|
| `complete` | archived and output present | compare the output ([02](02-validate-template-case.md) step 3) |
| `waiting` | still in input, younger than `--stale` minutes | wait, check the trigger |
| `stuck_in_input` | still in input, older than `--stale` | check the watcher/trigger and job history; do not re-drop |
| `archived_no_output` | job picked it up but produced nothing | check logs (below) and job history |
| `output_no_archive` | output with no archived input | ask the job owner; possibly an older run |

## Scan the logs for known signatures

```
WSL$  tools/pull-day-logs.sh /mnt/xpr03logs 2026-12-14
dgh ops logscan reports/logs/2026-12-14 --since "2026-12-14 10:00"
```

Built-in signatures include Quartz job error 6017 (CORE-702 batch issues), `CWNEN1000E` JNDI lookups, `JobBatchRunSL`, `TRM1801`/`TRM2001`, `ULA3701` and SQL truncation. Add your own with `--pattern NAME=REGEX`. Correlate the first error's timestamp with the job ID and the input file time.

## Before any replay

All four must be true, and written down:

1. Job history shows the run ended (failed or no-op), not still running.
2. The input file is not still in the input or archive path waiting for pickup.
3. No output and no delivery receipt exists for that key.
4. The job owner agrees to the replay and the delivery suppression is still in place.

If any is unknown, the case is BLOCKED, not a replay.
