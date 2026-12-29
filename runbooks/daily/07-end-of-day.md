# 07 End of day

**Goal:** the day's movement is measured, the stand-up is written, evidence is kept, and the other machines can pick up where you stopped. About 15 minutes.

## 1. Close out open cases

```
dgh matrix list --status PENDING
dgh matrix check
```

Anything you ran today should not still be PENDING. `check` must print `0 problem(s)`.

## 2. Keep the logs before they rotate (on a day with batch runs)

```
WSL$  tools/pull-day-logs.sh /mnt/xpr03logs
```

## 3. Snapshot and dashboard

```
dgh today --save
```

`today` records the snapshot (idempotent per day, safe to run twice), prints the dashboard, and writes the stand-up draft to `reports/standup-YYYYMMDD.md`. Read the "moved" line: if templates passing did not move, say why in the stand-up.

## 4. Log blockers and decisions explicitly

```
dgh log --kind blocker "No TEST VIP names yet; CORE-712 cannot start promotion rehearsal" --ref CORE-712
dgh log --kind decision "Treat Scanline >50 as a defect, not an approved difference (agreed with Francesca)"
```

Blockers appear in the stand-up under their own heading, with the Jira key.

## 5. Update the handoff

In `05-current-handoff.md` (project files): last verified case and evidence path, unresolved issues and owners, the next discriminating check, and any shared-environment action that needs a decision.

## 6. Sync

```
dgh sync pack --out C:\work\outbox\dgh-sync-latest.zip
```

or `git push`. See [04 Sync](04-sync-machines.md).
