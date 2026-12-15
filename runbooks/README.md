# Runbooks

Start here:

- **[BUILD-FROM-SCRATCH.md](BUILD-FROM-SCRATCH.md)** takes a clean laptop, jumpbox or CloudPC to a tested, configured `dgh`, with commentary on why each stage exists.
- **[UPDATE.md](UPDATE.md)** brings an existing folder to a new release without losing your engagement edits (`scripts/update-in-place.sh`).
- **[SETUP-CLOUDPC-JUMPBOX.md](SETUP-CLOUDPC-JUMPBOX.md)** finishes the CloudPC (WSL + Windows) and jumpbox setup, step by step, with the target folder layout.
- **[JUMPBOX-WORKSPACE.md](JUMPBOX-WORKSPACE.md)** moves files between the CloudPC and the jumpbox and sets up a zsh-like PowerShell there (`scripts/jumpbox-profile.ps1`).
- **DEV slowness:** [DEV-SLOWNESS-CHECKLIST.md](DEV-SLOWNESS-CHECKLIST.md) (one page to fill in), [DEV-SLOWNESS-INVESTIGATION.md](DEV-SLOWNESS-INVESTIGATION.md) (hypotheses H1 to H5 and the read-only jumpbox procedure), [TIMINGS.md](TIMINGS.md) (`dgh timings`, `make timings`, `make timings-compare`).
- **[FIELD-GUIDE.md](FIELD-GUIDE.md)** is the set of reps: the command sequences you will repeat daily, grouped by what you are working on (xPression framework, xDesign, xResponse prep, batch checkpoints, sample files, triage, status).

- **`make guide` / `just guide`** prints the same reps and stage procedures as runnable targets, with each target's responsibility, parameters and steps, right in the terminal.

Then two sets of procedures:

- **[daily/](daily/)** is the loop you run every working day until cutover: start, validate templates, log defects, check the batch intake, keep the machines in sync, close the day.
- **[stages/](stages/)** is what each template (or the environment) goes through once: S1 baseline to S8 promote, plus the environment audit, the rehearsal gate, and the TEST, UAT and cutover gates.

| Daily | When |
|---|---|
| [01 Morning start](daily/01-morning-start.md) | First 15 minutes, every machine you will use that day |
| [02 Validate one template case](daily/02-validate-template-case.md) | The repetitive loop, many times a day |
| [03 Log a defect](daily/03-log-defect.md) | Any FAIL, or any shared cause found |
| [04 Sync laptop, jumpbox and CloudPC](daily/04-sync-machines.md) | Before you switch machines |
| [05 Batch intake and log check](daily/05-batch-intake-and-logs.md) | After every DEV batch run, and before any replay |
| [06 Refresh test data](daily/06-refresh-test-data.md) | When a new sample arrives or a fixture is missing a shape |
| [07 End of day](daily/07-end-of-day.md) | Last 15 minutes |

| Stage | Exit evidence |
|---|---|
| [S1 Baseline](stages/S1-baseline.md) | Saved 4.6 output or approved expected output on file |
| [S2 Pre-flight](stages/S2-preflight.md) | Fixtures pass `dgh pf validate` |
| [S3 Migrate and map](stages/S3-migrate-and-map.md) | Template migrated or compiled in DEV, version recorded, mapping reviewed |
| [S4 Render](stages/S4-render.md) | Interactive and/or batch output on 23.4 DEV |
| [S5 Compare](stages/S5-compare.md) | `dgh compare` / `dgh pf verify` report against the baseline |
| [S6 Triage, fix, retest](stages/S6-triage-fix-retest.md) | Every difference is a defect, a fix with retest, or an approved difference |
| [S7 Sign-off](stages/S7-signoff.md) | Reviewer sign-off in the matrix |
| [S8 Promote to TEST](stages/S8-promote-to-test.md) | Promoted and smoke-checked in TEST |
| [E1 Environment audit](stages/E1-environment-audit.md) | `dgh audit run` report, diffed against the last run |
| [E2 Rehearsal gate](stages/E2-rehearsal-gate.md) | Toolkit proven on synthetic data before real evidence |
| [E3 TEST, UAT and cutover gates](stages/E3-test-uat-cutover.md) | Jira gates CORE-712 to CORE-716 closed in order |

## Conventions used in every runbook

**Where a command runs.** Each block is labelled:

- `PS>` Windows PowerShell on the jumpbox or CloudPC, from the repo root, using `.\dgh.ps1` (or `dgh.cmd` in cmd).
- `WSL$` bash on the laptop (WSL) or any Linux host, from the repo root, using `bin/dgh`.
- `Server` means something only the server owner runs. These runbooks never ask you to change a server.

Both launchers run the same Python code, so every `dgh ...` command below works in either shell. Examples use `dgh` for brevity; type `.\dgh.ps1` or `bin/dgh`.

**Exit codes.** `0` pass, `1` findings, `2` the tool or the input failed. A `1` is a result to read, not a crash.

**Statuses.** The matrix uses exactly `PENDING`, `PASS`, `FAIL`, `BLOCKED`, `APPROVED_DIFFERENCE`. `dgh matrix set` refuses a PASS without a baseline reference and evidence, and a FAIL without a defect ID.

**Data.** Only masked or synthetic data leaves the jumpbox. Real files stay in `engagements/aaalife/samples/raw/` and `corpus/`, both git-ignored and excluded from `dgh sync`. Rehearsal (injected) defects stay in `reports/` and never enter `tracker/defects.csv`, the matrix or Jira.

**Evidence wording.** Write what you observed. "Ran job 4411 at 10:12 ET, output matched baseline" is evidence. "Should be fixed" is not. Label causes as confirmed, inferred, or unknown.

**Shared environment.** Before anything that changes DEV for other people (template check-in, deployment, server config, batch submission into a watched folder) write down: environment, object, expected effect, and how you will verify it. Then do it, or ask the owner to.
