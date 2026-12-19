# docgenhandler (`dgh`)

One toolkit for the AAA Life xPression 4.6 SP1 to 23.4 SP1 upgrade. It runs beside OpenText xPression on the laptop (WSL), the jumpbox and the CloudPC, and covers what the vendor tools do not: test data, pre-flight checks, mapping, analogue composition, comparison and evidence, the migration path, environment audits, and a terminal dashboard of each day's progress.

It merges docgenplus (dgp), xpkit, docgen-profiler and the tk tool registry into one Python package with one dependency (lxml). See [docs/ORIGINS.md](docs/ORIGINS.md) for what came from where.

## Install

Python 3.11 or newer.

```
PS>   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1          # jumpbox / CloudPC
PS>   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Wheels C:\dgh-wheels   # offline
WSL$  scripts/setup.sh                                                    # laptop
```

Setup creates `.venv`, installs lxml (and pypdf if it can), runs `dgh doctor` and the test suite. Then use `.\dgh.ps1`, `dgh.cmd` or `bin/dgh` from the repo root. Without setup, `python -m docgenhandler` works from the repo root as long as lxml is installed.

Set the mask salt once per user from the team vault (never in a file): `setx DGH_MASK_SALT "<value>"` or `export DGH_MASK_SALT=...`.

## Daily use

```
dgh today            # snapshot + dashboard + stand-up draft
dgh dash             # dashboard only (add --ascii on old consoles)
dgh matrix add ...   # one row per template version x fixture x workflow x scenario
dgh matrix set C0007 pass --baseline ... --evidence ...
dgh log "text"       # journal line; most commands also log themselves
dgh sync pack        # sealed zip for the other machine; `dgh sync apply` there
```

Runbooks: [build from scratch](runbooks/BUILD-FROM-SCRATCH.md), the [field guide of daily reps](runbooks/FIELD-GUIDE.md), and [the daily and per-stage procedures](runbooks/README.md). Shell helpers: `scripts/dgh-profile.ps1`, `scripts/dgh-aliases.sh`.

## Command map

| Area | Commands |
|---|---|
| Daily | `today`, `dash`, `snapshot`, `standup`, `log`, `sync pack/verify/plan/apply` |
| Evidence | `matrix add/set/list/check/coverage`, `defects check`, `tracker init/status`, `jira summary` |
| Pre-flight (xpkit) | `pf validate/profile/profile-diff/infer-xsd/normalize/split/mask/transform/diff/verify/manifest/regress/explain` |
| Test data | `data synth/inject/scenarios/lab-corpus/lab-inject/lab-round/score` |
| Mapping and migration | `map scaffold/apply/coverage`, `migrate plan`, `inventory import` |
| Generation | `engine compose/parity` (XSLT analogue), `design/author/compose/respond` (CCM lab), `xsl lint/run`, `xml validate/diff` |
| Comparison | `compare` (XML, PDF text, pages, raster), `pf verify` (pairs, pages, fonts, index, job summary, PostScript via Ghostscript, address-block regions), `pf words` |
| Operations | `audit plan/run/diff/demo`, `ops logscan/reconcile`, `doctor`, `gate`, `tools list/info/run/new` |
| Watch (1.1.8) | `watch scan/run/status/ack/ticket`: continuous defect detection over logs, intake, job history and the document list, clustered by cause, new-vs-known ledger, redacted digest ([runbooks/WATCH.md](runbooks/WATCH.md)) |

Exit codes everywhere: `0` pass, `1` findings, `2` tool or input error.

## Layout

```
docgenhandler/        the package (pure Python + lxml)
engagements/aaalife/  the workspace: workspace.toml, preflight.toml, rules.toml, schemas, mapping,
                      Jira exports, tracker (matrix, defects, inventory), journal, audit config
runbooks/             daily/ and stages/
tools/                small self-describing scripts (`dgh tools list`)
examples/             fixtures and sample configs from the merged toolkits
tests/                unittest suite: python -m unittest discover -s tests -t .
scripts/              setup, offline wheels, robocopy/rsync sync
bin/dgh, dgh.cmd, dgh.ps1   launchers
```

The workspace is found from `--ws PATH`, then `DGH_WORKSPACE`, then the nearest `workspace.toml` above the current folder, then `engagements/aaalife`. Every path in `workspace.toml` is relative, so the same checkout works on every machine.

## Data rules

- Real client files go in `engagements/aaalife/samples/raw/` and `corpus/`. Both are git-ignored and excluded from `dgh sync`.
- Only masked (`dgh pf mask`) or synthetic (`dgh data synth`) data leaves the jumpbox.
- Rehearsal defects (`dgh data inject`, `dgh gate`) never enter `tracker/defects.csv`, the matrix or Jira. The matrix check and the dashboard exclude them.
- No credentials in any file. The audit reads SQL credentials from `DGP_SQL_USER` / `DGP_SQL_PASSWORD` in the shell.

## Tests

```
python -m unittest discover -s tests -t .
```

155 tests (1.1.7): the 60 ported docgenplus, CCM-lab and audit tests plus 75 for the new modules, including entry-point and packaging checks (`dgh flow --help`, `make guide` and `just guide` on a clean export, release manifest). Tests read a frozen copy of the engagement in `tests/fixtures/aaalife`, so editing `engagements/aaalife` never breaks them. They run in a few seconds, write only to temporary folders, and skip PDF checks when Poppler or pypdf is missing.

### Every command, end to end, on mock data

```
dgh tools run make-mock ~/work/mock                 # synthetic XML, PDF, PostScript, logs, job history, PFISH folders, Jira
dgh tools run smoke-all ~/work/mock ~/work/smoke-1  # runs all 80 command steps in a scratch workspace
```

`runbooks/COMMANDS-MOCK.md` lists every step with its exact arguments and expected exit code. If a command fails on real data but passes on mock, the tool works and the input or environment differs: start with `dgh doctor`.

## make and just

Every daily rep and stage procedure is a named target in both the `Makefile` and the `justfile` (generated from `docgenhandler/flows.py`, so they never drift):

```
make                     # or: just           list every target, grouped
make guide               # or: just guide     the developer guide: what each target is responsible for, its parameters, every step
make guide FLOW=cp0      # or: just guide cp0
make open-day            # or: just open-day
make case TEMPLATE=T014 WORKFLOW=batch SCENARIO="3 riders, NY"      # just case T014 batch "3 riders, NY"
make cp1 INPUT=... ARCHIVE=... OUTPUT=... DRY=1                     # DRY=1 shows the commands, runs nothing
make test                # or: just test       the test suite
make timings EVIDENCE=<logs|history.csv|output dir> [SOURCE=logs] [DEPLOYS=deploys.csv]   # read-only per-job timings
make timings-compare EVIDENCE=... SLOW=<job> FAST=<job>       # slow vs fast job, H1-H5 hints (runbooks/TIMINGS.md)
make doctor-tree         # or: just doctor-tree  does this folder match the release (catches half-applied updates)
```

On Windows install either tool once (`winget install Casey.Just` or `winget install ezwinports.make`); both call `dgh.cmd`. Without either, `dgh flow NAME KEY=VALUE` runs the same flows.
