# dgh watch: continuous defect detection (1.1.8)

`dgh watch` reads the evidence that arrives every day (batch and server logs, the intake XML, job-history exports and the repository document list) and turns it into findings. It groups the findings by root cause and keeps a ledger, so each run tells the team only what is **new**, what **came back**, and what is **growing**. Everything already known stays quiet until someone looks at it.

It only reads. It never submits, replays, moves or deletes anything. It writes only under `<workspace>/watch/`, which git ignores. It sends nothing: the digest is a file for a person to share.

## Where to run it

| Machine | What it watches | Data rule |
|---|---|---|
| Jumpbox (PowerShell) | Local copies of DEV logs from `\\DEV-LOG-ALIAS\logs`, intake XML from PFISH Input, job-history exports, the document-list export | Client data stays on the jumpbox. Digests and tickets are redacted, so they can be shared. |
| Laptop (WSL) | Masked or synthetic copies only (`dgh pf mask`, `dgh data synth`, `tools/make-mock.py`) | Never real intake |

Copy the files into `engagements/aaalife/inbox/...` first. On the jumpbox, use robocopy from the share. In WSL, use `tools/pull-day-logs.sh`. Do not point `watch.toml` at a live server folder that something else is still writing to.

## One-time setup

```
PS>  setx DGH_MASK_SALT "<team vault value>"     # stable redaction tokens across runs (same salt as pf mask)
PS>  mkdir engagements\aaalife\inbox\batch, engagements\aaalife\inbox\liberty, engagements\aaalife\inbox\intake, engagements\aaalife\inbox\jobhistory
PS>  .\dgh.ps1 watch run                          # first run: everything is NEW, a baseline for the next run
```

Edit `engagements/aaalife/watch.toml` to set the sources, the content groups that must never be skipped (`required_content`), and the policy rules. Anything marked CONFIRM is an assumption the team still has to agree.

## Commands

| Command | Use | Exit |
|---|---|---|
| `dgh watch scan PATH...` | One-off check of any files or folders: logs, intake XML, job-history CSV, document list. Clustered output, no ledger. Good for one ticket's log. | 1 if any cluster is at `--fail-on` (default error) |
| `dgh watch run [--full] [--interval N]` | Scans every source in watch.toml. Only new or changed files are read, unless `--full`. Updates the ledger and writes `watch/digests/latest.md`. | 1 when a NEW or RETURNING cluster is at `fail_on` |
| `dgh watch status [--all]` | The open clusters. `--all` adds acked and resolved ones. | 0 |
| `dgh watch ack FP --note "who, why"` | Accepts a known cause, such as an approved difference or a cause owned elsewhere. The note is required and goes into the journal. `--undo` reverses it. | 0 |
| `dgh watch ticket FP [--out file.md]` | A ticket-ready defect record in the project format. Facts come from the ledger. Anything not yet known is marked confirm. | 0 |
| `make watch` / `just watch` / `dgh flow watch INTERVAL=30` | Same as `watch run` plus `status`. | |

## What it detects

| Layer | Check | Source |
|---|---|---|
| environment | `env.class_missing`: one cluster per missing Java class, whichever wrapper exception logged it (CORE-770: `org.jdom.JDOMException`) | batch, server and post-batch logs |
| batch | `batch.exit_nonzero`: flags the "Job has completed" log line that still exits with level 3. `batch.all_documents_failed`, `batch.fatal_stop` (BATRUN3150, a consequence), unclassified ERROR/FATAL lines | batch logs |
| server | Every `dgh ops logscan` signature (Quartz 6017, CWNEN1000E, SQL truncation, ...), on WARN/ERROR lines only | Liberty logs |
| binding / data | `binding.op_field_unresolved`. When intake is configured, the run checks whether the field exists in the intake records. Absent means data or feed (layer `data`). Present means the mapping is wrong (layer `binding`). `TEST_*` fields are info. | batch log + intake |
| content | `content.textpiece_skipped`: a content group with no matching text piece, for example a state endorsement. It is an error when the group is in `required_content`. | batch logs |
| intake | All `dgh pf validate` codes (XSD, lengths, encoding, XP014 scanline), per file | intake XML |
| policy | Cross-field rules in watch.toml: GUID consistent across sections, PRINT needs an owner address, CSZ matches City/State/Zip, jurisdiction against issue state, state form suffix, effective date not after print date, placeholder values, allowed codes. Rule kinds: required, same, format, contains, date_order, sentinel, one_of, max_length, numeric_sum. Each can have a `when` condition. | intake XML |
| schedule | `jobs.slow` (docs/min under half the median) and `jobs.volume_drop`, `jobs.empty` | job-history CSV or job logs |
| inventory | Production documents with NEEDS_COMPILE, checked-out documents, families with copies but no production document, and drift since the last export (new, removed, role changed) | document-list export |
| delivery | PFISH stuck_in_input, archived_no_output, output_no_archive (optional `[sources.pfish]`) | folders |

## How a cluster moves

`new` on first sight, then `open`. It becomes `resolved` after `resolve_after` runs where its source was scanned and it did not appear. If it shows up again it is `regressed` and reported as BACK. An `acked` cluster never alerts again, but stays in `status --all` and still collects counts.

## Scheduling (read-only)

```
PS>  schtasks /Create /SC HOURLY /TN dgh-watch /TR "powershell -NoProfile -File C:\work\docgenhandler\dgh.ps1 watch run"
WSL$ crontab -e   ->   0 * * * *  cd ~/docgenhandler && bin/dgh watch run >> ~/dgh-watch.log 2>&1
```

Or leave a console open: `dgh watch run --interval 30`, and stop it with Ctrl+C. Exit code 1 means there is something new to look at. Paste `watch/digests/latest.md` into the team channel. Sending it automatically (Teams webhook or email) needs the team's approval first.

## Redaction

GUIDs and 9 to 12 digit numbers (policy numbers) become HMAC tokens that keep the state prefix, for example `KS_9955655203_102907__` becomes `KS-07d15ccb`. IP addresses become `<ip>`. Without `DGH_MASK_SALT`, tokens are per-run ordinals (`KS-#1`) and the digest says so. Evidence references are `file:line`, so whoever holds the original log can open the exact line.
