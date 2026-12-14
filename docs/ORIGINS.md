# Where each part came from

| Source (flattened export in project files) | What it was | What docgenhandler kept |
|---|---|---|
| `docgenplus-0.0.1.md` (dgp) | Python toolkit: XML/XSL helpers, inventory classifier, PDF/XML compare with masks, tracker, CCM lab (design/author/compose/respond), read-only environment audit | Ported whole as the core (`compare`, `config`, `doctor`, `inventory`, `normalize`, `tracker`, `xmlkit`, `audit/`, `ccm/`). CLI renamed `dgh`. Its 60 tests run unchanged apart from imports. The `docgen` Java helper and `audit-demo.sh` were replaced by Python (`dgh audit demo`). |
| `xpkit-0.0.1.md` | README, config schema, samples and tests for a pre-flight / output-verification tool; no source code in the export | Rebuilt from the spec as `docgenhandler/preflight.py` (`dgh pf ...`), codes XP001 to XP021, VF001 to VF010, MF001 to MF003. Checked against the xpkit quickstart: the bad sample gives the same 7 errors and 2 warnings, the v4.6 vs v23.4 outputs the same VF findings. Samples are in `examples/xpkit/`. |
| `docgenprofiler-0.0.1.md` | 48-template XSL practice lab: corpus generator, hidden-answer defect injector, scorer | `dgh data lab-corpus / lab-inject / lab-round / score`, plus the idea behind `dgh data inject` for the real Print_Request shape. |
| `tk-reference.md` | Personal tool registry: scripts that describe themselves in header comments | `dgh tools list / info / run / new` over `tools/`, with the same `@name @description @usage @when @tags @platform` headers. Shipped tools: `xml-peek`, `letter-codes`, `env-reach` (PowerShell), `pull-day-logs` (WSL). |
| `xmigrate-0.0.1.md` | Standalone prototype built before this repository's structure was in view: a pure-stdlib (zipfile + xml.etree, no lxml) rule engine for Word-authored (`.docx`) xPression-for-Word templates — tracked changes, content controls, field codes, embedded objects, legacy `.doc`, data-bound custom XML, smart punctuation, control characters, merged/nested tables — plus a CLI (`scan`/`fix`/`queue-v4`/`normalize-v4-output`) and a tkinter GUI. No overlap with `preflight.py`: xpkit/preflight validates the Print_Request **data** XML; xmigrate validates the Word **authoring template** it never touched (docgenhandler's own `config.py` still lists `.docx` only as an opaque binary extension for `pf verify`/`compare` output checks). Folded in whole as `docgenhandler/wordkit.py` (`dgh pf word-scan` / `dgh pf word-fix`), on `preflight.py`'s `Finding`/`FileResult`/report machinery with new codes WD001-WD012 (`dgh pf explain WD00x` works the same as for XP/VF/MF). The separate CLI, GUI and manual v4-fallback-queue folder were dropped as redundant once wired into `dgh`: the existing `matrix`/`tracker`/`log` commands already cover "what still needs a human," so `word-fix` just reports what's left rather than re-inventing a queue. One addition beyond the prototype: `w:dataBinding` content controls now get their own code (WD008) with the bound XPath shown, instead of being lumped under the generic content-control finding (WD006) as in the prototype — see `samples/README.md`. |
| `docgenportal-0.0.1.md` | Empty Angular scaffold with SOAP stubs | Not merged: nothing executable for the migration yet. |
| `devflow-reference.md` | Generic MCP development workflow tool | Not merged: unrelated to document generation. |
| `opentextviewer-0.0.1.md` | Viewer for a Greek New Testament text corpus ("OpenText" the linguistics project, not OpenText the vendor) | Not merged: unrelated. |

## New in docgenhandler

| Module | Purpose |
|---|---|
| `workspace.py` | One `workspace.toml` per engagement: deadline, target, relative paths, Jira files, ordered gates |
| `testdata.py` | Synthetic corpus from a masked sample, rehearsal defect injection, zero/one/many scenarios |
| `mapping.py` | CSV mapping specs with transforms and `[]` repeating groups; scaffold, apply, coverage |
| `migrate.py` | Migration path from the repository document list: action, priority, wave, planned date, stage S1 to S8 |
| `jira.py` | Jira CSV exports: buckets, gates in order, overdue, unassigned, defect clusters |
| `matrix.py` | The validation matrix contract (02 csv): status rules, coverage |
| `progress.py` | Journal (`events.jsonl`), daily snapshots, deltas, stand-up |
| `dashboard.py` | Terminal dashboard: KPIs, coverage bar, burn-up, defects, Jira, gates, today's impact |
| `sync.py` | Sealed zip transfer with SHA-256 manifest and journal merge |
| `ops.py` | Log signature scan, input/archive/output reconciliation |
| `engine.py` | XSLT composition analogue and parity |
| `gate.py` | Six-stage rehearsal or real gate; audit demo |
| `wordkit.py` | Word-authored xDesign template checks and safe repairs (from xmigrate, see above): `dgh pf word-scan` / `dgh pf word-fix`, codes WD001-WD012 |
