# dgh field guide: the reps

The runbooks say what to do once. This guide covers what you will repeat until you stop thinking about it. Each **rep** is a fixed sequence for one kind of work, in the order you run it, with what to look at before moving on. Learn the reps and the flags follow.

Shell notes: commands are written as `dgh ...`. In PowerShell that is `.\dgh.ps1 ...` from the repo root, or plain `dgh` once `scripts\dgh-profile.ps1` is loaded. In WSL it is `bin/dgh ...`, or plain `dgh` once `scripts/dgh-aliases.sh` is sourced. `^` continues a line in cmd, `` ` `` in PowerShell, `\` in bash. Examples use template `T014`, case `C0007` and dates in the week of 14 December: substitute your own.

A word on scope: `dgh` works **beside** xPression. It never opens a Designer package, calls xResponse, or submits a batch job. It prepares what goes in, checks what comes out, watches the folders and logs in between, and keeps the evidence. The reps below are grouped by which part of xPression you are working with at that moment.

---

## The day at a glance

| When | Rep | Short form (helpers loaded) |
|---|---|---|
| Arrive | [Open the day](#rep-1-open-the-day) | `dgunpack`, `dgday`, `dgh jira summary` |
| Morning block | [xDesign](#b-xdesign-template-work) or [xResponse](#c-xresponse-preparation) work, one template at a time | `dgcase`, `dgv`, `dgdiff`, `dgset` |
| Template source is Word-authored | [Rep B0](#b-xdesign-template-work) before B1 | `dgh pf word-scan`, `dgh pf word-fix` |
| Around each batch run | [Batch checkpoints](#d-batch-document-processing-checkpoints) CP0 to CP3 | `dgh ops reconcile`, `dgh ops logscan` |
| When DEV misbehaves | [xPression framework](#a-xpression-framework-and-environment) | `dgh tools run env-reach`, `dgh audit run --only` |
| New data arrives | [Sample files](#e-generating-good-sample-files) | `dgh pf mask`, `dgh data synth` |
| A difference appears | [Compare and triage](#f-compare-and-triage) then [Defects](#g-defects-and-jira) | `dgdiff`, `dgh compare` |
| Before the stand-up or a lead asks | [Status](#h-status-for-the-stand-up-and-leads) | `dgh standup`, `dgh matrix coverage` |
| Leave | [Close the day](#rep-2-close-the-day) | `dgpend`, `dgday --save`, `dgpack` |
| Once a week | [Practice](#i-practice-reps) | `dgh data lab-round` |

---

## Rep 1: open the day

```
dgh sync verify ~/dgh-sync-latest.zip ; dgh sync apply ~/dgh-sync-latest.zip .     # only if you worked elsewhere
dgh ws show
dgh today
dgh jira summary
dgh migrate plan
dgh log --kind decision "Today: <three outcomes>"
```

Look for: every path `ok`; on the dashboard, which number did not move yesterday; in Jira, which gate is blocked and what is overdue; in the plan, today's `planned_date` rows. Those rows are your queue.

## Rep 2: close the day

```
dgh matrix list --status PENDING
dgh matrix check
dgh today --save
dgh log --kind blocker "<what is stuck, who owns it>" --ref CORE-xxx
dgh sync pack --out ~/dgh-sync-latest.zip
```

Look for: no PENDING row you actually ran; `0 problem(s)`; the "moved" line on the dashboard. If templates passing did not move, the stand-up needs a reason.

## Rep 3: switch machines

```
dgh sync pack --out <outbox>/dgh-sync-latest.zip        # on the machine you leave
dgh sync verify <inbox>/dgh-sync-latest.zip             # on the machine you reach
dgh sync plan   <inbox>/dgh-sync-latest.zip .
dgh sync apply  <inbox>/dgh-sync-latest.zip .
```

The plan line `N new, N changed, N merged` should match what you expect. Journals merge; raw data, corpus and reports never travel.

---

## A. xPression framework and environment

You are dealing with the platform itself: the Liberty server, VIPs, the repository database, the PFISH shares, the logs. Everything here is read-only.

**Rep A1: "is DEV up?" (jumpbox or CloudPC, on VPN)**

```
dgh tools run env-reach
dgh audit run engagements/aaalife/audit/dev.toml --only CORE-588 --out reports/audit/quick-$(date +%H%M)
```

`env-reach` answers in seconds: app on 9443, both VIPs on 443, SQL on 1433, PFISH on 445. If all are open and the problem persists, the issue is above the network.

**Rep A2: full environment audit and what changed**

```
dgh audit plan engagements/aaalife/audit/dev.toml
dgh audit run  engagements/aaalife/audit/dev.toml --out reports/audit/dev-20261214-0900
dgh audit diff reports/audit/dev-20261211-0900 reports/audit/dev-20261214-0900
```

Read the diff before the report: `regressed` lines are what broke since last time. Each check names its Jira key, so the evidence goes straight to the right issue. Narrow with `--only CORE-746` (VIP names) or `--skip sql-*`.

**Rep A3: what are the logs saying**

```
WSL$  tools/pull-day-logs.sh /mnt/xpr03logs 2026-12-14
dgh ops logscan reports/logs/2026-12-14 --since 2026-12-14T10:00
dgh ops logscan reports/logs/2026-12-14 --pattern ORA=ORA-\d+ --pattern TIMEOUT="timed out" --json
```

Known signatures: Quartz 6017 (batch issues, CORE-702), `CWNEN1000E` (JNDI), `JobBatchRunSL`, `TRM1801`/`TRM2001`, `ULA3701`, SQL truncation (CORE-764). The first timestamp of the first signature, lined up against the job ID and input file time, is usually the answer.

**Rep A4: the toolkit side**

```
dgh doctor
dgh --version
```

Run when two machines disagree on a result. Fonts and Poppler versions differ more often than people expect.

---

## B. xDesign template work

You are migrating, compiling or editing a template in the DEV Designer profile on the jumpbox. `dgh` brackets the Designer work: prove the input before, record the change, prove the output after.

**Rep B0: the template is Word-authored ("xPression for Word")**

Run this *before* B1 whenever the template's source is a `.docx` that goes through the Word plugin into xDesign, rather than one built directly in Designer. This is where most "imports but garbled" and "fails on import" reports start.

```
dgh pf word-scan path/to/T014.docx -r reports/T014-word
dgh pf explain WD006                                      # what a code means, same as pf explain for XP/VF/MF
dgh pf word-fix path/to/T014.docx -o reports/T014-fixed -r reports/T014-word-fix
```

Look for: WD001/WD002/WD003 (legacy `.doc`, malformed XML, embedded OLE objects) are hard stops — these need a Word-side fix before anything else is worth trying. WD005/WD006/WD007/WD010/WD011 (tracked changes, content controls, field codes, control characters, smart punctuation) are exactly what `word-fix` resolves automatically — re-run `word-scan` on its output to confirm. WD008 (a content control bound to a custom XML data island) is reported with the bound XPath but never auto-fixed: confirm with xDesign whether the importer resolves the binding or needs the literal cached text, then decide by hand. WD009 (merged or nested tables) is also never auto-fixed — flattening would change what the table means, so this one goes to a human every time, same as a complex `pf verify` table difference.

Why before B1: the mapping and data-shape checks in B1 assume the template's own markup is clean. A content control or an unresolved tracked change in the source can make a perfectly good data mapping look broken in Designer, costing time chasing the wrong layer — triage order matters here the same way it does in [section F](#f-compare-and-triage).

**Rep B1: before you open the template**

```
dgh matrix add --template T014 --workflow designer --environment DEV --template-version 3 --scenario "migrate+compile"
dgh pf validate engagements/aaalife/corpus/candidate-inputs/T014.xml
dgh map apply engagements/aaalife/mapping/print_request.scaffold.csv engagements/aaalife/corpus/candidate-inputs/T014.xml --out reports/T014-mapped.xml
```

Look for: the input is clean (or its finding is known), and the mapping reports no `required source missing` for the fields this template binds. If the template expects a field the data does not have, you just found the defect without opening Designer.

**Rep B2: the template expects a different data shape**

```
dgh map coverage engagements/aaalife/mapping/print_request.scaffold.csv engagements/aaalife/corpus/synthetic
# edit the mapping CSV: target path, transform (trim|maxlen:50|money:2|date:...), required=yes
dgh map apply engagements/aaalife/mapping/print_request.scaffold.csv engagements/aaalife/samples/T001_policy.masked.xml --out reports/mapped.xml
dgh pf diff engagements/aaalife/samples/T001_policy.masked.xml reports/mapped.xml
```

Put shape changes in the mapping, not in the template, so one fix serves every template that binds the field.

**Rep B3: XSLT pieces (pre-processing, analogue templates)**

```
dgh xsl lint path/to/prep.xsl
dgh pf transform --xslt path/to/prep.xsl -o reports/prep engagements/aaalife/corpus/synthetic
dgh pf validate reports/prep
```

**Rep B4: after check-in**

```
dgh log --kind run "T014 v3 checked in to DEV (Designer profile DEV); expected: Scanline field widened"
dgh matrix set C0007 pass --version 3 --baseline "n/a: designer step" --evidence "Designer check-in note T014 v3"
```

Then render ([C](#c-xresponse-preparation) or [D](#d-batch-document-processing-checkpoints)) and compare ([F](#f-compare-and-triage)). A check-in is a shared-environment change: the log line names environment, object, expected effect and how you will verify it.

---

## C. xResponse preparation

You are about to generate interactive output. The rep makes sure the record you use is the right one and the result is comparable.

**Rep C1: pick the record**

```
dgh tools run xml-peek engagements/aaalife/samples/T001_policy.masked.xml --count 5
dgh tools run letter-codes engagements/aaalife/corpus/synthetic
```

`xml-peek` streams a big file and shows policy number, letter code, form and company of the first records. `letter-codes` counts which letter/form combinations a folder covers, so you can pick a record that exercises the template under test.

**Rep C2: make the record safe and valid**

```
dgh pf mask engagements/aaalife/samples/raw/T014_record.xml -o engagements/aaalife/samples/T014_record.masked.xml
dgh pf validate engagements/aaalife/samples/T014_record.masked.xml
```

**Rep C3: cover the conditional sections**

```
dgh data scenarios engagements/aaalife/samples/T014_record.masked.xml --xpath //Policy_Tables/Policy_Table --out engagements/aaalife/corpus/scenarios/T014 --counts 0,1,3
```

Zero, one and many of a repeating section are where templates break. Use all three in xResponse.

**Rep C4: record and compare**

```
dgh matrix add --template T014 --workflow interactive --environment DEV --template-version 3 --fixture-id T014-1item --scenario "1 policy table" --baseline-reference corpus/baseline/T014
# generate the preview in xResponse, save it to corpus/candidate/T014/
dgh pf diff corpus/baseline/T014/policy.xml corpus/candidate/T014/policy.xml
dgh compare corpus/baseline corpus/candidate --out reports/T014-compare
dgh matrix set C0008 pass --baseline corpus/baseline/T014 --evidence reports/T014-compare --job <request id>
```

---

## D. Batch document processing checkpoints

Four checkpoints for every batch run. Do not skip one because the job "looks fine": most batch defects here surfaced as a job that ended normally with wrong or missing output.

**CP0: before the file is dropped**

```
dgh pf validate T014_20261214_1012.xml -r reports/batch-T014-cp0
dgh pf split T014_20261214_1012.xml -o reports/batch-T014-records
dgh pf manifest create reports/batch-T014-records reports/batch-T014-input-manifest.json
dgh log --kind run "CP0 T014: job POL_PRINT_DEV, file T014_20261214_1012.xml, N records, delivery suppressed (confirmed with <owner>)"
```

Look for: zero errors, or known findings only. A unique filename with a timestamp is what makes CP1 to CP3 traceable.

**CP1: pickup (repeat every few minutes)**

```
dgh ops reconcile --input <input share> --archive <archive share> --output <output share> --glob "*T014*" --key "(T\d{3}_\d{8}_\d{4})" --stale 30
```

`waiting` then `complete` is the good path. `stuck_in_input` after the stale window: check the watcher and trigger, do not drop a second copy. `archived_no_output`: go to CP2 now.

**CP2: terminal state and logs**

```
dgh ops logscan <log folder or reports/logs/DATE> --since 2026-12-14T10:12
dgh log --kind run "CP2 T014: job <id> ended <status> at <time>; signatures: <none | list>"
```

**CP3: output**

```
dgh pf verify corpus/baseline/T014 corpus/candidate/T014 -r reports/batch-T014-cp3
dgh compare corpus/baseline corpus/candidate --out reports/batch-T014-compare
dgh matrix set C0009 pass --baseline corpus/baseline/T014 --evidence reports/batch-T014-compare --job <job id>
```

Reconcile counts: records in (CP0) = archived = outputs + rejects. Any gap is a finding.

**Replay gate.** Only replay when all four are written down: job history shows a terminal state; the input is not waiting in input or archive; no output and no delivery receipt exists for the key; the job owner agrees and delivery is still suppressed. Otherwise the case is BLOCKED.

**Regression over a whole run (v4.6 vs v23.4 outputs side by side):**

```
dgh pf regress --inputs <inputs dir> --v46 corpus/baseline --v234 corpus/candidate -r reports/regress-20261214
```

---

## E. Generating good sample files

Good samples are masked, valid, shaped like production, and cover the edge cases. This is the order.

```
dgh pf mask engagements/aaalife/samples/raw/T003_policy.xml -o engagements/aaalife/samples/T003_policy.masked.xml   # 1 mask (jumpbox)
dgh pf validate engagements/aaalife/samples/T003_policy.masked.xml                                                  # 2 valid?
dgh pf profile-diff engagements/aaalife/samples/T001_policy.masked.xml engagements/aaalife/samples/T003_policy.masked.xml   # 3 new shape?
dgh pf infer-xsd engagements/aaalife/samples/*.masked.xml -o engagements/aaalife/schemas/print_request.inferred.xsd      # 4 only if 3 showed new paths
dgh data synth engagements/aaalife/samples/T003_policy.masked.xml --out engagements/aaalife/corpus/synthetic-T003 --count 50 --seed 3   # 5 volume
dgh data scenarios engagements/aaalife/samples/T003_policy.masked.xml --xpath //Policy_Tables/Policy_Table --out engagements/aaalife/corpus/scenarios/T003 --counts 0,1,3   # 6 edges
dgh tools run letter-codes engagements/aaalife/corpus/synthetic-T003                                                # 7 coverage
```

Variations you will reach for:

| Need | Command |
|---|---|
| one file per record from a big extract | `dgh pf split big.xml -o reports/records` |
| fix BOM, encoding, stray control characters in a fixture | `dgh pf normalize bad.xml -o reports/fixed --fix-control-chars` |
| reproducible corpus for a demo or a test | same `--seed` every time |
| rehearsal defects for practice (never client evidence) | `dgh data inject corpus/synthetic-T003 --out corpus/rehearsal-T003 --count 10 --seed 7` |
| check a masked file before it leaves the jumpbox | search it for one real name and one real policy number |

---

## F. Compare and triage

```
dgh pf diff baseline.xml candidate.xml                          # one document, fastest answer
dgh pf diff baseline.xml candidate.xml --json > reports/d.json   # same, for a ticket
dgh compare corpus/baseline corpus/candidate --out reports/wave1-compare     # whole wave
dgh pf verify corpus/baseline corpus/candidate -r reports/wave1-verify       # pages, fonts, index, job summary
dgh pf explain VF006                                             # what a code means
```

Triage by first divergent layer, in this order, and stop at the first one that differs: input (`pf validate`), mapping (`map apply` + `pf diff`), repeats and conditions (scenarios 0/1/many), shared asset (same difference on other templates?), render (`pf verify` pages and fonts), archive and delivery (CP1 to CP3).

Masks that keep coming up as noise go into `rules.toml` and `preflight.toml` `[diff]` once, not into your head.

---

## G. Defects and Jira

```
dgh jira summary                                 # is there already a cluster for this?
# add a row to engagements/aaalife/tracker/defects.csv (client defects only)
dgh defects check engagements/aaalife/tracker
dgh matrix set C0007 fail --defect CORE-731 --actual "<what you saw>" --evidence reports/T014-verify
dgh log --kind defect "T014 Scanline truncation, same cause as CORE-731" --ref CORE-731
```

One defect per shared cause, every affected case listed. The Policy Print cluster (CORE-730, 731, 764, 770) is the first place to look for anything about Policy Print batch, data exceptions or truncation.

---

## H. Status for the stand-up and leads

```
dgh standup                         # markdown, paste into Teams or the stand-up doc
dgh standup --save                  # also writes reports/standup-YYYYMMDD.md
dgh matrix coverage                 # templates PASS / FAIL / BLOCKED / PENDING vs target, by workflow and source
dgh dash --ascii --no-color > reports/dash-20261214.txt     # a snapshot of the screen for an email
dgh migrate plan --reserve 3        # is the pace still possible?
```

Numbers on these screens exclude rehearsal and synthetic cases automatically. Say "templates passing" only for templates whose rows are all PASS or APPROVED_DIFFERENCE.

---

## I. Practice reps

Once a week, or when onboarding one of the internal developers:

```
dgh data lab-round reports/lab-$(date +%m%d) --count 48 --seed 5
# triage each non-PASS id into reports/lab-.../answers/my_diagnosis.csv (id,category)
dgh data score reports/lab-1214/answers/mutation_log.json reports/lab-1214/answers/my_diagnosis.csv --minutes 40
dgh audit demo
dgh gate --count 50 --seed 9
```

The score shows accuracy and minutes per defect. A falling minutes-per-defect is the clearest sign the reps are sticking.

---

## Cheat sheet

| I want to | Type |
|---|---|
| see where we are | `dgh dash` |
| start or end the day | `dgh today` / `dgh today --save` |
| note something | `dgh log "text"` (`--kind blocker/decision/defect/meeting/access`, `--ref CORE-x`) |
| new case | `dgh matrix add --template T --workflow batch|interactive|designer --scenario "..."` |
| record a result | `dgh matrix set C0007 pass|fail|blocked|approved_difference ...` |
| what is still open | `dgh matrix list --status PENDING` |
| is this file OK | `dgh pf validate FILE` |
| is this Word template OK | `dgh pf word-scan FILE` |
| fix what's safe in a Word template | `dgh pf word-fix FILE -o OUT` |
| what does code X mean | `dgh pf explain XP014` (same for WD and VF/MF codes) |
| are these two the same | `dgh pf diff A B` |
| compare a wave | `dgh compare BASE CAND --out reports/x` |
| mask a real file | `dgh pf mask RAW -o NAME.masked.xml` |
| make test data | `dgh data synth SAMPLE --out DIR --count N --seed S` |
| what happened to a batch file | `dgh ops reconcile --input ... --archive ... --output ...` |
| what do the logs say | `dgh ops logscan DIR --since TIME` |
| is DEV reachable | `dgh tools run env-reach` |
| what changed in DEV | `dgh audit diff OLD NEW` |
| Jira state | `dgh jira summary` |
| move to another machine | `dgh sync pack` then `dgh sync verify` / `apply` |

## Flags that mean the same thing everywhere

| Flag | Meaning |
|---|---|
| `--ws PATH` | use another workspace (or set `DGH_WORKSPACE`) |
| `-c FILE` | pre-flight config instead of the workspace's `preflight.toml` |
| `-r DIR` | write JSON, JUnit and HTML reports to DIR |
| `--out` / `-o` | output file or folder (never overwritten: pick a new name) |
| `--json` | machine-readable output |
| `--ascii --no-color` | plain output for old consoles, files and emails |
| `--seed N` | same data every time |

Exit codes are the same everywhere: `0` pass, `1` findings, `2` tool or input error. In a PowerShell script check `$LASTEXITCODE`; in bash, `$?`. Setting `DGH_NO_JOURNAL=1` stops commands writing to the journal, which is useful for scratch runs you do not want in the stand-up.
