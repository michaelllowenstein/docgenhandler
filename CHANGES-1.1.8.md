# docgenhandler 1.1.8 (18 December 2026)

1.1.8 = 1.1.7 plus `dgh watch`: continuous defect detection over the logs, batch runs, intake and templates that now arrive every day. See [runbooks/WATCH.md](runbooks/WATCH.md).

## Added

- `docgenhandler/watch.py` with `dgh watch scan | run | status | ack | ticket`.
  - Parses xBatch BatchRunner logs (the `Batcherror.log` shape), Liberty `messages.log` and post-batch logs. Findings get a layer (environment, server, batch, intake, data, binding, content, delivery, schedule, inventory), a severity, the template (BDT name), redacted document tokens and `file:line` evidence.
  - Clusters findings by cause, never by document. On the CORE-770 log, 4,600 DEBUG and 33 WARN/ERROR/FATAL lines reduce to one environment cause (`org.jdom.JDOMException` missing), four batch consequences, one content warning (Suicide Amendatory Endorsement skipped for KS and AK) and seven test-only output-profile fields.
  - Correlates unresolved output-profile fields with the intake records, so it can say data/feed vs. mapping.
  - Policy rules on intake records, configured in `engagements/aaalife/watch.toml`.
  - Inventory hygiene and drift between document-list exports (reuses `inventory.analyze`). Job throughput and volume regressions (reuses `timings`). PFISH reconcile (reuses `ops.reconcile`).
  - A ledger in `<workspace>/watch/` (git-ignored): new, open, acked, resolved, regressed. Incremental by file size and mtime. Each run writes a digest under `watch/digests/` and a line in `runs.jsonl`.
  - Ticket-ready defect text in the project's defect format.
- Flows `watch` and `watch-ticket` (Makefile and justfile regenerated).
- `tests/test_watch.py`: 16 tests on synthetic data, covering clustering, the completed-but-errlevel-3 trap, required content, test fields, redaction, policy rules, correlation, job regressions, the full ledger life cycle, document-list drift and missing sources.
- `tools/smoke-all.py`: 2 more steps (82).

## Changed

- `tools/make-mock.py`: each mock record now has one GUID across all sections, and `Extra_String` follows the jurisdiction, as in the real export. Before, the new policy rules flagged every mock record.
- `.gitignore`: `engagements/*/watch/` and `engagements/*/inbox/`.

Tests: 171 run, OK (2 skipped) on Linux with lxml. `smoke-all`: 82 of 82. Not run on Windows, the jumpbox or the CloudPC.
