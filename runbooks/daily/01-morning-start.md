# 01 Morning start

**Goal:** every machine you will touch today has the same toolkit and journal, the environment still answers, and you know the three things that matter most today. About 15 minutes.

## 1. Bring this machine up to date

If you worked on another machine last, apply its sync bundle first ([04 Sync](04-sync-machines.md)).

```
PS>  .\dgh.ps1 sync verify C:\work\inbox\dgh-sync-latest.zip
PS>  .\dgh.ps1 sync plan   C:\work\inbox\dgh-sync-latest.zip .
PS>  .\dgh.ps1 sync apply  C:\work\inbox\dgh-sync-latest.zip .
```

Expect `ok` from verify and a plan line like `0 new, 3 changed, 1 merged`. If verify reports a hash mismatch, do not apply; re-pack on the source machine.

## 2. Check the toolkit and workspace

```
dgh doctor
dgh ws show
```

`doctor` must show lxml. Java, Poppler and pypdf are optional (PDF page checks skip without them). `ws show` should list every path as `ok` except `baseline` and `candidate` on machines that do not hold real outputs.

## 3. Check the environment still answers (jumpbox or CloudPC, on VPN)

```
PS>  .\dgh.ps1 tools run env-reach
```

All five lines should read `open`. A `CLOSED` line is a network or VPN problem: stop and isolate it with [E1 Environment audit](../stages/E1-environment-audit.md) before blaming a template.

## 4. Refresh Jira

Export the CORE board filter to CSV (same columns as the files in `engagements/aaalife/jira/`), save it as `jira/outstanding_YYYY-MM-DD.csv`, and point `workspace.toml` `[paths] jira` at the newest file(s).

```
dgh jira summary
```

Read three sections: **Gates in order** (which gate is blocked and by what), **Overdue**, **Unassigned and unresolved**. CORE-593 (the 100-template migration story) being unassigned is itself a risk to raise.

## 5. Look at the board and pick today's work

```
dgh dash
dgh migrate plan
```

`dash` shows templates passing against the straight line to 31 Dec, open client defects by root cause, gates and yesterday's movement. `migrate plan` writes `reports/migration/migration_path.csv`: filter it to today's `planned_date` and `next_stage` to get the queue for [02 Validate one template case](02-validate-template-case.md).

Pick at most three outcomes for the day and log them:

```
dgh log --kind decision "Today: T014-T018 through S5; close CORE-731 retest; get TEST VIP names (CORE-712)"
```

## If something is off

| Symptom | Next check |
|---|---|
| `dgh` not found | Run from the repo root, or `scripts\setup.ps1` once |
| `ws show` says `missing` for preflight/xsd | You are in the wrong folder, or the sync skipped a file; `dgh sync plan` again |
| Jira summary shows 0 issues | The CSV header changed; open it and compare with `jira/core_technology_2026-12-09.csv` |
