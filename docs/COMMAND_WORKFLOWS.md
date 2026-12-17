# Every dgh command: what it is for, and a short lower-case alias

17 December 2026 · docgenhandler 1.1.7 · extends `COMMANDS-MOCK.md` (16 December)

This is `COMMANDS-MOCK.md` with three additions:

1. **Workflows at a glance**: the pieces of work the commands belong to, tied to the Jira tickets they serve.
2. **Aliases**: 90 lower-case shell functions (bash, zsh and PowerShell) that take only the arguments that change. Each one prints a reminder of what it is for and which arguments it needs.
3. **The original command table**, with two new columns: the likely workflow and the alias that runs it.

The workflow notes are **inferred** from the Jira export of 15 December (`core_technology_2026-12-15`), the ticket descriptions, `DAILY-AND-FIRST-TICKET.md` and the stage runbooks (S1 to S8, E1 to E3). Nobody on the client side has confirmed them.

## 1. Workflows at a glance

| Workflow | Jira | Run on | Aliases, in the order you would use them |
| --- | --- | --- | --- |
| Daily rhythm | CORE-544 epic (deadline 31 Dec) | WSL, then jumpbox | `applysyncbundle` → `summarisejiraexport` → `planmigrationqueue` → `showtoday` → `logtodaysgoals` → `packsyncbundle` … `endday` |
| One template validation case (Part B, S1 to S7) | CORE-592 policy print, CORE-594 annual statement, CORE-593 templates | Jumpbox | `openpolicyprintcase` (or `opentemplatecase`, `openxresponsepreviewcase`) → `preflighttemplateinput` → render in xResponse or batch → `comparetemplatewithbaseline` → `diffxmlbymeaning` / `readpdfwords` if it differs → `maskxmlforwsl` → `markcasepassed` / `markcasefailed` / `markcaseblocked` → `checkvalidationmatrix` |
| Input defects | CORE-764 over-length string causing SQL truncation; XP014 scanline; CORE-789 QA list | Jumpbox for real files, WSL for masked | `checkxmlwellformed` → `validatepolicyprintxml` → `explainpreflightcode` → `profilexmlfields` (good and bad) → `compareinputprofiles` |
| Policy Print batch failing, unattended scheduling | CORE-770, CORE-707 | Jumpbox (logs), WSL (masked copies) | `scanbatchlogsforerrors` → `peekbatchxml` → `splitbatchxml` → `validatepolicyprintxml` on the split records → `reconcilepfishfolders` before any replay |
| Post-batch and vendor delivery | CORE-710; CORE-670 LOB PostScript; CORE-671 Exela envelope window | Jumpbox | `scanpostbatchlogs` → `manifestoutputfolder` when sending → `checkoutputagainstmanifest` at receipt → `verifyprintoutputwithbaseline` / `readpdfwords` for the address block |
| Performance gate and DEV slowness | CORE-714 | Either (logs masked first) | `timejobsfromhistorycsv` (4.6 baseline) → `timejobsfromlogs` (23.4) → `compareslowandfastjob` |
| Environment and restore rehearsal | CORE-709; CORE-720/721 stability parents | Jumpbox | `checkdevports` → `runenvironmentaudit` before → change → `runenvironmentaudit` after → `diffenvironmentaudits` |
| Migrating 4.6 outputs and mappings | CORE-593, S3 | Either | `lintxslt` → `transformv46outputs` → `regressv46againstv234`; `scaffoldfieldmapping` → `applyfieldmapping` → `checkmappingcoverage` |
| Rehearsal gate | E2; exit evidence for CORE-709 and CORE-714 | Either | `rehearsedocumentgate` → `checkdefectslog` |
| Test data | runbook 06 | Either | `synthesizetestrecords`, `buildjurisdictionscenarios`, `injectknowndefects` |
| CCM authoring lab | none (practice) | Either | `compiletexttemplate`, `linttemplatepackage`, `previewtemplatewithrecord`, `composetemplatebatch` |

CORE-729 (xAdmin versioning page shows the wrong document count) and CORE-788 (xResponse eCor) are UI defects. No dgh command reproduces them. `importdocumentinventory` gives you a repository document count to compare against what CORE-729 shows.

## 2. Aliases

### Install

Copy the four files into `scripts/` of the repo on each machine: `dgh-workflow-aliases.txt` (the definitions), `dgwf.py` (the runner), `dgh-workflow-aliases.sh` and `dgh-workflow-aliases.ps1` (the loaders).

```zsh
# WSL$ CloudPC zsh (or bash): add after the dgh-aliases.sh line in ~/.zshrc
echo 'source ~/work/docgenhandler/scripts/dgh-workflow-aliases.sh' >> ~/.zshrc
source ~/.zshrc
dghaliases | tail -1        # expect: 90 alias(es). ...
```
```powershell
# PS> jumpbox: add after the dgh-profile.ps1 line in $PROFILE
Add-Content $PROFILE '. C:\work\docgenhandler\scripts\dgh-workflow-aliases.ps1'
. $PROFILE
dghaliases | Select-Object -Last 1     # expect: 90 alias(es). ...
```

### Use

| You type | What happens |
| --- | --- |
| `dghaliases` | Every alias, grouped by workflow, with its arguments and one line on what it is for. `[jumpbox]` marks jumpbox steps. |
| `dghaliases batch` | Only the aliases matching a word: a workflow, a ticket (`dghaliases CORE-710`), a dgh command (`dghaliases logscan`) or part of a name. |
| `validatepolicyprintxml -h` | The full reminder for one alias: purpose, workflow, where to run it, how many arguments, and the dgh command it expands to. |
| `validatepolicyprintxml` | Too few arguments: the same reminder on stderr, and exit 2. Nothing runs. |
| `validatepolicyprintxml corpus/candidate-inputs/T001.xml` | Prints `+ dgh pf validate corpus/candidate-inputs/T001.xml -r reports/pf-2026-12-17`, then runs it. The exit code is dgh's. |

Example reminder:
```text
validatepolicyprintxml <file-or-folder> [reportdir]
  Pre-flight Print_Request XML against preflight.toml and the inferred XSD (exit 1 = findings)
  workflow: Input pre-flight and data defects (S2; CORE-764, CORE-770, CORE-789)
  run on:   both    needs 1 argument, up to 2; extra arguments go to dgh
  runs:     dgh pf validate {1} -r {2:-reports/pf-@TODAY@}
```

Rules that apply to every alias:
- **Arguments in order.** `<x>` is required and `[x]` is optional. To skip an optional argument and still give a later one, pass `-`. For example, `openxresponsepreviewcase T003 "renewal letter" - F002` skips the version.
- **Extra arguments go to dgh.** Anything after the alias's own arguments is passed on to the last dgh command, so `showtoday --ascii --no-color` and `maskxmlforwsl in out --salt ...` still work.
- **Defaults are dated.** An optional output folder defaults to `reports/<name>-YYYY-MM-DD`, relative to where you run it. The Part B aliases (`preflighttemplateinput`, `comparetemplatewithbaseline`) expect to run from `engagements/aaalife`, the same as the runbook.
- **Jumpbox steps warn elsewhere.** A `[jumpbox]` alias run in WSL prints a one-line reminder that real client data and matrix edits belong on the jumpbox, then runs anyway, so it still works on mock and masked copies.
- **One definition file.** Add or change an alias by editing one line in `dgh-workflow-aliases.txt`. Both shells pick it up the next time the profile loads. The header of that file explains the format.
- **No clashes.** The existing short aliases (`dgv`, `dgcase`, `dgset` …) and the jumpbox tools (`xpull`, `xresponse`, `dgsalt` …) are unchanged.

### Every alias

#### Daily rhythm (Part A, End of day)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `startday` | none | both | `dgh flow open-day` |
| `endday` | none | jumpbox | `dgh flow close-day` |
| `showtoday` | none | both | `dgh today` |
| `showdashboard` | none | both | `dgh dash` |
| `writestandup` | none | both | `dgh standup` |
| `recordsnapshot` | none | both | `dgh snapshot` |
| `lognote` | <text> [kind: note/run/fix/defect/blocker/decision/meeting/access] | both | `dgh log --kind {2:-note} {1}` |
| `logtodaysgoals` | <"ticket 1; ticket 2; ticket 3"> | both | `dgh log --kind decision Today:~{1}` |
| `summarisejiraexport` | [core_technology.csv ...] | wsl | `dgh jira summary {1?}` |
| `planmigrationqueue` | none | wsl | `dgh migrate plan` |

#### Moving state between WSL and the jumpbox

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `packsyncbundle` | [zip] | both | `dgh sync pack --out {1:-@HOME@/dgh-sync-latest.zip}` |
| `verifysyncbundle` | <zip> | both | `dgh sync verify {1}` |
| `previewsyncbundle` | <zip> [dest] | both | `dgh sync plan {1} {2:-.}` |
| `applysyncbundle` | <zip> [dest] | both | `dgh sync verify {1} && dgh sync apply {1} {2:-.}` |

#### DEV environment and toolkit health (A6, E1, CORE-709)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `checkdevports` | none | jumpbox | `dgh tools run env-reach` |
| `checktoolkithealth` | none | both | `dgh doctor` |
| `runtoolkitselftest` | none | both | `dgh selftest` |
| `showworkspace` | none | both | `dgh ws show` |
| `createworkspace` | <dir> [name] [deadline YYYY-MM-DD] | both | `dgh ws init {1} --name {2:-Scratch} --deadline {3:-2026-12-31}` |
| `planenvironmentaudit` | [audit.toml] | both | `dgh audit plan {1:-@WS@/audit/dev.toml}` |
| `runenvironmentaudit` | [audit.toml] [outdir] | jumpbox | `dgh audit run {1:-@WS@/audit/dev.toml} --out {2:-reports/audit-@TODAY@} --quiet` |
| `diffenvironmentaudits` | <before/report.json> <after/report.json> | both | `dgh audit diff {1} {2}` |

#### One template validation case (Part B, S1-S7; CORE-592, CORE-594, CORE-593)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `opentemplatecase` | <template> <workflow: batch/interactive/designer/other> <scenario> [version] [fixture] | jumpbox | `dgh matrix add --template {1} --workflow {2} --scenario {3} --environment DEV --template-version={4?} --fixture-id={5?}` |
| `openpolicyprintcase` | <template> [version] [fixture] | jumpbox | `dgh matrix add --template {1} --workflow batch --scenario policy-print --environment DEV --template-version={2?} --fixture-id={3?}` |
| `openannualstatementcase` | <template> [version] [fixture] | jumpbox | `dgh matrix add --template {1} --workflow batch --scenario annual-statement --environment DEV --template-version={2?} --fixture-id={3?}` |
| `openxresponsepreviewcase` | <template> <scenario> [version] [fixture] | jumpbox | `dgh matrix add --template {1} --workflow interactive --scenario {2} --environment DEV --source-system xResponse~preview --template-version={3?} --fixture-id={4?}` |
| `preflighttemplateinput` | <template> | jumpbox | `dgh pf validate corpus/candidate-inputs/{1}.xml -r reports/{1}-pf` |
| `comparetemplatewithbaseline` | <template> | jumpbox | `dgh compare corpus/baseline/{1} corpus/candidate/{1} --out reports/{1}-compare ; dgh pf verify corpus/baseline/{1} corpus/candidate/{1} -r reports/{1}-verify` |
| `markcasepassed` | <case-id> <baseline> <evidence> [job-or-request-id] | jumpbox | `dgh matrix set {1} pass --baseline {2} --evidence {3} --job={4?}` |
| `markcasefailed` | <case-id> <defect-key> <evidence> ["what differed"] | jumpbox | `dgh matrix set {1} fail --defect {2} --evidence {3} --actual={4?}` |
| `markcaseblocked` | <case-id> <"missing prerequisite"> | jumpbox | `dgh matrix set {1} blocked --actual {2}` |
| `markcaseapproveddifference` | <case-id> <evidence> <"approved expected result"> | jumpbox | `dgh matrix set {1} approved_difference --evidence {2} --expected {3}` |
| `listpendingcases` | none | both | `dgh matrix list --status PENDING` |
| `listcasesfortemplate` | <template> | both | `dgh matrix list --template {1}` |
| `checkvalidationmatrix` | none | both | `dgh matrix check` |
| `showmatrixcoverage` | none | both | `dgh matrix coverage` |

#### Comparing outputs (S5)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `comparebaselinewithcandidate` | <baseline-dir> <candidate-dir> [outdir] | both | `dgh compare {1} {2} --out {3:-reports/compare-@TODAY@}` |
| `verifyprintoutputwithbaseline` | <baseline-dir> <candidate-dir> [reportdir] | both | `dgh pf verify {1} {2} -r {3:-reports/verify-@TODAY@}` |
| `diffxmlbymeaning` | <a.xml> <b.xml> | both | `dgh pf diff {1} {2}` |
| `diffxmlraw` | <a.xml> <b.xml> | both | `dgh xml diff {1} {2}` |
| `readpdfwords` | <file.pdf> [page] | both | `dgh pf words {1} --page {2:-1}` |

#### Input pre-flight and data defects (S2; CORE-764, CORE-770, CORE-789)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `validatepolicyprintxml` | <file-or-folder> [reportdir] | both | `dgh pf validate {1} -r {2:-reports/pf-@TODAY@}` |
| `checkxmlwellformed` | <file-or-folder> [more ...] | both | `dgh xml validate {1}` |
| `explainpreflightcode` | <code, e.g. XP014> | both | `dgh pf explain {1}` |
| `profilexmlfields` | <file-or-folder> [out.json] | both | `dgh pf profile {1} -o {2:-reports/profile-@TODAY@.json}` |
| `compareinputprofiles` | <good.json> <bad.json> | both | `dgh pf profile-diff {1} {2}` |
| `inferprintrequestschema` | <file-or-folder> [out.xsd] | both | `dgh pf infer-xsd {1} -o {2:-reports/inferred-@TODAY@.xsd}` |
| `splitbatchxml` | <batch.xml> [outdir] | both | `dgh pf split {1} -o {2:-reports/split-@TODAY@}` |
| `peekbatchxml` | <batch.xml> [count] | both | `dgh tools run xml-peek {1} --count {2:-2}` |
| `maskxmlforwsl` | <file-or-folder> <outdir> | jumpbox | `dgh pf mask {1} -o {2}` |
| `normalizexmlfolder` | <file-or-folder> <outdir> | both | `dgh pf normalize {1} -o {2}` |
| `convertrecordtoxml` | <record.json or .csv> <out.xml> | both | `dgh normalize {1} {2}` |

#### Synthetic test data

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `synthesizetestrecords` | <sample.xml> [count] [outdir] | both | `dgh data synth {1} --count {2:-5} --out {3:-reports/synth-@TODAY@}` |
| `buildjurisdictionscenarios` | <sample.xml> <xpath> [outdir] | both | `dgh data scenarios {1} --xpath {2} --out {3:-reports/scenarios-@TODAY@}` |
| `injectknowndefects` | <corpus-dir> [count] [outdir] | both | `dgh data inject {1} --count {2:-2} --out {3:-reports/injected-@TODAY@}` |
| `makemockdata` | <empty-dir> | both | `dgh tools run make-mock {1}` |
| `smoketestallcommands` | <mock-dir> <outdir> | both | `dgh tools run smoke-all {1} {2}` |

#### Policy Print batch and scheduling (CORE-770, CORE-707)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `scanbatchlogsforerrors` | <log-dir> | both | `dgh ops logscan {1}` |
| `reconcilepfishfolders` | <input-dir> [archive-dir] [output-dir] | both | `dgh ops reconcile --input {1} --archive={2?} --output={3?} --all` |

#### Post-batch and downstream delivery (CORE-710, CORE-670, CORE-671)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `scanpostbatchlogs` | <log-dir> | both | `dgh ops logscan {1}` |
| `manifestoutputfolder` | <folder> <manifest.json> | both | `dgh pf manifest create {1} {2}` |
| `checkoutputagainstmanifest` | <folder> <manifest.json> | both | `dgh pf manifest check {1} {2}` |

#### Performance (CORE-714, DEV slowness)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `timejobsfromlogs` | <log-dir> [outdir] | both | `dgh timings jobs {1} --source logs --out {2:-reports/timings-@TODAY@}` |
| `timejobsfromhistorycsv` | <jobhistory.csv> [outdir] | both | `dgh timings jobs {1} --source csv --job-col JOB_ID --doc-col DOCUMENT_ID --template-col TEMPLATE --start-col START_TIME --end-col END_TIME --out {2:-reports/timings-csv-@TODAY@}` |
| `compareslowandfastjob` | <log-dir> <slow-job> <fast-job> [deploys.csv] [outdir] | both | `dgh timings compare {1} --source logs --slow {2} --fast {3} --deploys={4?} --out {5:-reports/timings-compare-@TODAY@}` |

#### Migrating 4.6 outputs and mappings (CORE-593, S3)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `lintxslt` | <file.xsl> | both | `dgh xsl lint {1}` |
| `runxslt` | <file.xsl> <in.xml> <out.xml> | both | `dgh xsl run {1} {2} {3}` |
| `transformv46outputs` | <input-dir> <file.xsl> [outdir] | both | `dgh pf transform {1} --xslt {2} -o {3:-reports/transformed-@TODAY@}` |
| `regressv46againstv234` | <inputs-dir> <v46-dir> <v234-dir> <config.json> [reportdir] | both | `dgh pf regress --inputs {1} --v46 {2} --v234 {3} -c {4} -r {5:-reports/regress-@TODAY@}` |
| `composewithengine` | <file.xsl> <input-dir> [outdir] | both | `dgh engine compose {1} {2} --out {3:-reports/engine-@TODAY@}` |
| `checkengineparity` | <dir-a> <dir-b> [outdir] | both | `dgh engine parity {1} {2} --out {3:-reports/engine-parity-@TODAY@}` |
| `scaffoldfieldmapping` | <sample.xml> [map.csv] | both | `dgh map scaffold {1} --out {2:-reports/map-@TODAY@.csv}` |
| `applyfieldmapping` | <map.csv> <file.xml> [outdir] | both | `dgh map apply {1} {2} --out {3:-reports/mapped-@TODAY@}` |
| `checkmappingcoverage` | <map.csv> <xml-dir> | both | `dgh map coverage {1} {2}` |
| `importdocumentinventory` | <likely_active_docs.csv> [out.csv] | both | `dgh inventory import {1} --out {2:-reports/inventory-@TODAY@.csv}` |

#### Rehearsal gate and tracking (E2; CORE-709, CORE-714, CORE-789)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `rehearsedocumentgate` | [count] [outdir] | both | `dgh gate --count={1?} --out {2:-reports/gate-@TODAY@}` |
| `checkdefectslog` | [tracker-dir] | jumpbox | `dgh defects check {1:-@WS@/tracker}` |
| `inittemplatetracker` | <dir> <templates, e.g. T001-T003> | both | `dgh tracker init {1} --templates {2}` |
| `updatetrackerfromcompare` | <tracker-dir> <parity.json> [outdir] | both | `dgh tracker status {1} --report {2} --out {3:-reports/tracker-status-@TODAY@}` |

#### CCM authoring lab (practice, no Jira ticket)

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `compiletexttemplate` | <template.txt> <out.xml> | both | `dgh author compile {1} {2}` |
| `linttemplatepackage` | <template.xml> | both | `dgh design lint {1}` |
| `inspecttemplatepackage` | <template.xml> | both | `dgh design inspect {1}` |
| `previewtemplatewithrecord` | <template.xml> <record.xml> | both | `dgh design preview {1} {2}` |
| `composetemplatebatch` | <template.xml> <records-dir> [outdir] | both | `dgh compose {1} {2} --out {3:-reports/composed-@TODAY@}` |
| `openresponsecase` | <template.xml> <record.xml> [store-dir] | both | `dgh respond new {1} {2} --store {3:-reports/cases}` |

#### Toolkit

| Alias | Arguments | Run on | Runs |
| --- | --- | --- | --- |
| `listdghtools` | none | both | `dgh tools list` |
| `rundghtool` | <tool> [args ...] | both | `dgh tools run {1}` |
| `listdghflows` | none | both | `dgh flow list` |
| `previewdghflow` | <flow> [KEY=VALUE ...] | both | `dgh flow --dry-run {1}` |
| `rundghflow` | <flow> [KEY=VALUE ...] | both | `dgh flow {1}` |

## 3. Every command, with its workflow and alias

Each line below is a command that `tools/smoke-all.py` runs and checks. Use it as a copy-and-paste reference: swap the mock paths for real ones when you work on real files (on the jumpbox only).

### Setup (once per machine)

```zsh
# WSL$ CloudPC zsh
cd ~/work/docgenhandler
M=~/work/mock; O=~/work/smoke-$(date +%Y%m%d-%H%M); R=$PWD; W=$PWD/engagements/aaalife
bin/dgh tools run make-mock $M          # 58 synthetic files; refuses a non-empty folder
export DGH_MASK_SALT=mock-salt-123        # pf mask needs a salt of 8+ characters
bin/dgh tools run smoke-all $M $O        # runs everything below in a scratch workspace; expect 80 of 80 ok
```

```powershell
# PS> jumpbox, or CPC-PS> CloudPC PowerShell
cd C:\work\docgenhandler
$M='C:\work\mock'; $O="C:\work\smoke-$(Get-Date -Format yyyyMMdd-HHmm)"; $R=$PWD.Path; $W="$R\engagements\aaalife"
dgh tools run make-mock $M
$env:DGH_MASK_SALT='mock-salt-123'
dgh tools run smoke-all $M $O
```

`smoke-all` copies the engagement workspace into `$O/ws` and points `DGH_WORKSPACE` at it, so matrix, journal and tracker commands never touch your real files. When you run the commands below by hand, `matrix`, `log`, `snapshot` and `flow` write to your real workspace. Run them by hand only when you mean it, or set `DGH_WORKSPACE` to a scratch copy first.

Exit codes: `0` pass, `1` findings (expected for several mock inputs, which are built to contain defects), `2` tool or input error.

| Step | Command (zsh; in PowerShell use `$M`, `$O`, `$R`, `$W` the same way and `dgh` for `bin/dgh`) | Expected exit | Likely workflow (inferred from the Jira board and runbooks) | Alias |
| --- | --- | --- | --- | --- |
| doctor | `bin/dgh doctor` | 0 or 1 | Toolkit health. First check whenever a command fails on real data but passes on the mock. | `checktoolkithealth` |
| selftest | `bin/dgh selftest` | 0 | Toolkit health, after an update (docgenhandler-UPDATE-runbook). | `runtoolkitselftest` |
| ws show | `bin/dgh ws show` | 0 | Daily A1/open-day: confirms which workspace dgh writes to before you record anything. | `showworkspace` |
| ws init | `bin/dgh ws init $O/ws-new --name Mock --deadline 2026-12-31` | 0 | Setup: a scratch workspace, so rehearsals never touch the real matrix. | `createworkspace $O/ws-new Mock 2026-12-31` |
| xml validate | `bin/dgh xml validate $M/xml/PR_001.xml $M/xml/PR_002.xml` | 0 | S2 pre-flight, first layer: is the input well-formed at all. CORE-770 and CORE-764 start here. | `checkxmlwellformed $M/xml/PR_001.xml $M/xml/PR_002.xml` |
| xml validate (broken) | `bin/dgh xml validate $M/xml-broken/PR_bad_unclosed.xml` | 1 | Same, showing what a malformed record looks like (exit 1). | `checkxmlwellformed $M/xml-broken/PR_bad_unclosed.xml` |
| xml diff | `bin/dgh xml diff $M/corpus/baseline/T002/T002_request.xml $M/corpus/candidate/T002/T002_request.xml` | 1 | S5 compare, raw: two XML requests with no masks. Use for the template's own XML, not dated output. | `diffxmlraw A.xml B.xml` |
| xsl lint | `bin/dgh xsl lint $R/examples/xpkit/xslt/v46_index_to_v234.xsl` | 0 or 1 | S3 migrate-and-map (CORE-593): static check of a 4.6-to-23.4 stylesheet before using it. | `lintxslt file.xsl` |
| xsl run | `bin/dgh xsl run $R/examples/xpkit/xslt/v46_index_to_v234.xsl $R/examples/xpkit/outputs/v46/POL-1002.xml $O/xsl-out.xml` | 0 | S3 (CORE-593): apply that stylesheet to one 4.6 output. | `runxslt file.xsl in.xml out.xml` |
| normalize | `bin/dgh normalize $M/records/PR_001.json $O/normalized.xml` | 0 | Test data: turn one flat record (JSON or CSV) into a Print_Request XML. | `convertrecordtoxml rec.json out.xml` |
| pf validate | `bin/dgh pf validate $M/xml -r $O/pf-validate` | 0 or 1 | S2 pre-flight (Part B3) for every case: CORE-592 policy print, CORE-594 annual statement, CORE-764. | `validatepolicyprintxml $M/xml $O/pf-validate` |
| pf validate (broken) | `bin/dgh pf validate $M/xml-broken -r $O/pf-validate-broken` | 1 | Same, on known-bad inputs: XP001 malformed, XP014 63-digit scanline, the CORE-764 over-length address. | `validatepolicyprintxml $M/xml-broken` |
| pf profile A | `bin/dgh pf profile $M/xml -o $O/profile-a.json` | 0 | CORE-764 (string longer than the schema, SQL truncation): field lengths of a passing set. | `profilexmlfields $M/xml $O/profile-a.json` |
| pf profile B | `bin/dgh pf profile $M/xml-broken/PR_long_field.xml -o $O/profile-b.json` | 0 | CORE-764: field lengths of the failing record. | `profilexmlfields bad.xml $O/profile-b.json` |
| pf profile-diff | `bin/dgh pf profile-diff $O/profile-a.json $O/profile-b.json` | 0 or 1 | CORE-764 / CORE-770: which field grew past its limit between the good and the bad batch. | `compareinputprofiles a.json b.json` |
| pf infer-xsd | `bin/dgh pf infer-xsd $M/xml -o $O/inferred.xsd` | 0 | S2: infer the Print_Request schema from samples. Its findings are questions for the reviewer, not rules. | `inferprintrequestschema $M/xml` |
| pf normalize | `bin/dgh pf normalize $M/xml -o $O/pf-normalized` | 0 | S5 support: normalize order and whitespace so diffs show only real changes. | `normalizexmlfolder in outdir` |
| pf split | `bin/dgh pf split $M/xml-batch/Policy_Print_batch.xml -o $O/split` | 0 | CORE-770 Policy Print batch failure: split the batch into one file per record to find the record that breaks it. | `splitbatchxml batch.xml` |
| pf mask | `bin/dgh pf mask $M/xml -o $O/masked --salt mock-salt-123` | 0 | Part B6: mask evidence before it leaves the jumpbox (needs DGH_MASK_SALT; dgsalt on the jumpbox). | `maskxmlforwsl in outdir` |
| pf transform | `bin/dgh pf transform $R/examples/xpkit/outputs/v46 --xslt $R/examples/xpkit/xslt/v46_index_to_v234.xsl -o $O/transformed` | 0 | S3 (CORE-593): apply the 4.6-to-23.4 stylesheet to a folder of 4.6 outputs. | `transformv46outputs indir file.xsl` |
| pf diff | `bin/dgh pf diff $M/corpus/baseline/T002/T002_request.xml $M/corpus/candidate/T002/T002_request.xml` | 1 | S5 compare (Part B5/B6): semantic XML diff with the GUID and date masks applied. | `diffxmlbymeaning a.xml b.xml` |
| pf verify (pdf, ps, txt) | `bin/dgh pf verify $M/corpus/baseline $M/corpus/candidate -r $O/pf-verify` | 1 | S5 (Part B5): PDF, PostScript and text check against the baseline. Also the evidence for CORE-670 (LOB PostScript) and CORE-671 (Exela, address-window position). | `verifyprintoutputwithbaseline base cand` |
| pf words | `bin/dgh pf words $M/corpus/candidate/T003/T003_letter.pdf --page 1` | 0 | S6 triage: the words and positions on a page, to show what moved (for example the address block for CORE-671 envelope testing). | `readpdfwords file.pdf 1` |
| pf manifest create | `bin/dgh pf manifest create $M/corpus/baseline $O/manifest.json` | 0 | CORE-710 post-batch delivery and CORE-670/671 vendor samples: record exactly what was sent. | `manifestoutputfolder folder manifest.json` |
| pf manifest check | `bin/dgh pf manifest check $M/corpus/baseline $O/manifest.json` | 0 | CORE-710: prove what arrived (archive, vendor, downstream) matches the manifest. | `checkoutputagainstmanifest folder manifest.json` |
| pf regress | `bin/dgh pf regress --inputs $R/examples/xpkit/inputs --v46 $R/examples/xpkit/outputs/v46 --v234 $R/examples/xpkit/outputs/v234 -c $R/examples/xpkit/xpkit.config.json -r $O/pf-regress` | 0 or 1 | S3/S5 (CORE-593): xpkit regression, same inputs through 4.6 and 23.4. | `regressv46againstv234 inputs v46 v234 config.json` |
| pf explain | `bin/dgh pf explain VF013` | 0 | Any pre-flight or verify finding: what the code means and what to check next. | `explainpreflightcode XP014` |
| compare | `bin/dgh compare $M/corpus/baseline $M/corpus/candidate --out $O/compare` | 1 | S5 (Part B5): the main baseline-versus-candidate compare; writes parity.json for the tracker. | `comparebaselinewithcandidate base cand` |
| engine compose A | `bin/dgh engine compose $R/examples/xpkit/xslt/v46_index_to_v234.xsl $R/examples/xpkit/outputs/v46 --out $O/engine-a` | 0 | S3 (CORE-593): compose through the XSLT engine analogue. | `composewithengine file.xsl indir` |
| engine compose B | `bin/dgh engine compose $R/examples/xpkit/xslt/v46_index_to_v234.xsl $R/examples/xpkit/outputs/v46 --out $O/engine-b` | 0 | Same, a second time, to prove the run repeats. | `composewithengine file.xsl indir $O/engine-b` |
| engine parity | `bin/dgh engine parity $O/engine-a $O/engine-b --out $O/engine-parity` | 0 | S3: the two compositions match. | `checkengineparity a b` |
| data synth | `bin/dgh data synth $M/xml/PR_001.xml --out $O/synth --count 5` | 0 | Test data (06-refresh-test-data): synthetic records instead of customer records. | `synthesizetestrecords sample.xml 5` |
| data inject | `bin/dgh data inject $M/corpus/baseline --out $O/injected --count 2` | 0 | Test data: plant known defects to prove compare catches them (also used by the gate). | `injectknowndefects corpus 2` |
| data scenarios | `bin/dgh data scenarios $M/xml/PR_001.xml --xpath //Jurisdiction --out $O/scenarios` | 0 | Test data: one record per jurisdiction (or any field), for coverage across states. | `buildjurisdictionscenarios sample.xml //Jurisdiction` |
| data lab-corpus | `bin/dgh data lab-corpus $O/lab` | 0 | CCM lab practice (CCM_LAB.md). Not on a Jira ticket. | none |
| data lab-inject | `bin/dgh data lab-inject $O/lab --seed 7` | 0 | CCM lab practice. | none |
| data lab-round | `bin/dgh data lab-round $O/lab2 --seed 7` | 0 | CCM lab practice. | none |
| map scaffold | `bin/dgh map scaffold $M/xml/PR_001.xml --out $O/map.csv` | 0 | S3 (CORE-593): start a field-mapping spec from a sample. | `scaffoldfieldmapping sample.xml` |
| map apply | `bin/dgh map apply $O/map.csv $M/xml/PR_002.xml --out $O/mapped` | 0 or 1 | S3: apply the mapping spec to a file. | `applyfieldmapping map.csv in.xml` |
| map coverage | `bin/dgh map coverage $O/map.csv $M/xml` | 0 or 1 | S3: which corpus fields the mapping misses. | `checkmappingcoverage map.csv xmldir` |
| migrate plan | `bin/dgh migrate plan` | 0 | Daily A3: today's queue and the pace needed for the 31 Dec deadline (CORE-544 epic). | `planmigrationqueue` |
| inventory import | `bin/dgh inventory import $W/samples/likely_active_docs.csv --out $O/inventory.csv` | 0 | Daily A3 input: the repository document list (likely_active_docs.csv). Related to CORE-729 document counts. | `importdocumentinventory docs.csv` |
| author compile | `bin/dgh author compile $R/examples/ccm/CLAIM_ACK.txt $O/CLAIM_ACK.xml` | 0 | CCM lab: compile a plain-text template. | `compiletexttemplate in.txt out.xml` |
| design lint | `bin/dgh design lint $R/examples/ccm/CLAIM_ACK.xml` | 0 | CCM lab: static checks on a template package. | `linttemplatepackage t.xml` |
| design inspect | `bin/dgh design inspect $R/examples/ccm/CLAIM_ACK.xml` | 0 | CCM lab: fields, conditions and repeats in a template package. | `inspecttemplatepackage t.xml` |
| design preview | `bin/dgh design preview $R/examples/ccm/CLAIM_ACK.xml $R/examples/ccm/records/C1001.xml` | 0 | CCM lab: render one record. | `previewtemplatewithrecord t.xml rec.xml` |
| compose | `bin/dgh compose $R/examples/ccm/CLAIM_ACK.xml $R/examples/ccm/records --out $O/composed` | 0 or 1 | CCM lab: batch composition. | `composetemplatebatch t.xml recdir` |
| respond new | `bin/dgh respond new $R/examples/ccm/CLAIM_ACK.xml $R/examples/ccm/records/C1001.xml --store $O/cases` | 0 | CCM lab: interactive case with review. | `openresponsecase t.xml rec.xml` |
| tracker init | `bin/dgh tracker init $O/tracker --templates T001-T003` | 0 | Tracking a template range through S5 (older tracker; the matrix is the main record now). | `inittemplatetracker dir T001-T003` |
| tracker status | `bin/dgh tracker status $O/tracker --report $O/compare/parity.json --out $O/tracker-status` | 0 or 1 | Tracking: update the tracker from a compare parity.json. | `updatetrackerfromcompare dir parity.json` |
| defects check | `bin/dgh defects check $W/tracker` | 0 or 1 | Part B7 after a FAIL, and CORE-789 (QA master defect list): validate defects.csv. | `checkdefectslog` |
| matrix add | `bin/dgh matrix add --template T001 --workflow batch --scenario policy-print --environment DEV` | 0 | Part B2: record the case before running anything (CORE-592, CORE-594, every template). Jumpbox only. | `openpolicyprintcase T001` |
| matrix list | `bin/dgh matrix list` | 0 | Daily / End of day: what is still PENDING. | `listpendingcases` |
| matrix check | `bin/dgh matrix check` | 0 or 1 | Part B7 and End of day: matrix consistency (expect 0 problems). | `checkvalidationmatrix` |
| matrix coverage | `bin/dgh matrix coverage` | 0 | Status updates: passed / failed / blocked / pending by template. | `showmatrixcoverage` |
| audit plan | `bin/dgh audit plan $R/examples/audit/demo.toml` | 0 | E1 environment audit and CORE-709 (restore and schema-upgrade rehearsal): list the read-only checks. | `planenvironmentaudit` |
| audit run A | `bin/dgh audit run $R/examples/audit/demo.toml --out $O/audit-a --quiet` | 0 or 1 | E1 / CORE-709: audit before a change (restore, patch, config). | `runenvironmentaudit dev.toml $O/audit-a` |
| audit run B | `bin/dgh audit run $R/examples/audit/demo.toml --out $O/audit-b --quiet` | 0 or 1 | E1 / CORE-709: audit after the change. | `runenvironmentaudit dev.toml $O/audit-b` |
| audit diff | `bin/dgh audit diff $O/audit-a/report.json $O/audit-b/report.json` | 0 or 1 | E1 / CORE-709: what changed, as reversibility evidence. | `diffenvironmentaudits a.json b.json` |
| audit demo | `bin/dgh audit demo` | 0 or 1 | Demo of the audit on sample data only. | none |
| ops logscan (liberty) | `bin/dgh ops logscan $M/logs/liberty` | 1 | CORE-770 (Policy Print batch failing) and CORE-707 (unattended Policy Print and CorrBatchJob): known Liberty and job-log signatures. | `scanbatchlogsforerrors logdir` |
| ops logscan (post-batch) | `bin/dgh ops logscan $M/logs/postbatch` | 1 | CORE-710 (post-batch scripts): Post_Batch log signatures such as robocopy exit 16. | `scanpostbatchlogs logdir` |
| ops reconcile | `bin/dgh ops reconcile --input $M/pfish/input --archive $M/pfish/archive --output $M/pfish/output --all` | 1 | CORE-707 / CORE-710, and before any replay: match intake to archive to output in the PFISH folders. | `reconcilepfishfolders in archive out` |
| timings jobs (logs) | `bin/dgh timings jobs $M/logs/jobs --source logs --out $O/timings-logs` | 0 | CORE-714 (TEST performance gate) and the DEV slowness investigation: per-job timings from logs. | `timejobsfromlogs logdir` |
| timings jobs (csv) | `bin/dgh timings jobs $M/jobhistory/prod46_jobhistory.csv --source csv --job-col JOB_ID --doc-col DOCUMENT_ID --template-col TEMPLATE --start-col START_TIME --end-col END_TIME --out $O/timings-csv` | 0 | CORE-714: the 4.6 PROD job-history baseline for comparison. | `timejobsfromhistorycsv history.csv` |
| timings compare | `bin/dgh timings compare $M/logs/jobs --source logs --slow J200 --fast J100 --deploys $M/deploys.csv --out $O/timings-compare` | 0 or 1 | CORE-714 / DEV slowness: why a slow job differs from a fast one, with deploy windows. | `compareslowandfastjob logdir J200 J100` |
| jira summary | `bin/dgh jira summary $M/jira/core_technology_mock.csv` | 0 | Daily A2: gates in order, overdue, unassigned and defect clusters from the Jira export. | `summarisejiraexport` |
| log | `bin/dgh log --kind note 'smoke test entry'` | 0 | Daily: journal lines that feed the stand-up. | `lognote "text"` |
| snapshot | `bin/dgh snapshot` | 0 | Daily: today's metrics for the trend in dash and standup. | `recordsnapshot` |
| standup | `bin/dgh standup` | 0 | Daily: the stand-up file. | `writestandup` |
| today | `bin/dgh today --ascii --no-color` | 0 | Daily A4: snapshot + dashboard + stand-up draft. | `showtoday` |
| dash | `bin/dgh dash --ascii --no-color` | 0 | Daily: dashboard only. | `showdashboard` |
| gate | `bin/dgh gate --count 6 --out $O/gate` | 0 or 1 | E2 rehearsal gate: the 100-document gate on synthetic data, before the real exports. Feeds CORE-709/714 exit evidence. | `rehearsedocumentgate` |
| flow list | `bin/dgh flow list` | 0 | Toolkit: the named flows (open-day, case, pass, fail, logs ...). | `listdghflows` |
| flow case (dry run) | `bin/dgh flow --dry-run case TEMPLATE=T001 WORKFLOW=batch SCENARIO=policy-print` | 0 | Part B2 as a flow: shows what would run. | `previewdghflow case TEMPLATE=T001 WORKFLOW=batch SCENARIO=policy-print` |
| tools list | `bin/dgh tools list` | 0 | Toolkit: helper scripts. | `listdghtools` |
| tools run xml-peek | `bin/dgh tools run xml-peek $M/xml-batch/Policy_Print_batch.xml --count 2` | 0 | CORE-770: look at the first records of a large batch without opening it. | `peekbatchxml batch.xml 2` |
| sync pack | `bin/dgh sync pack --out $O/sync.zip` | 0 | Daily A5 / End of day: send state to the other machine. | `packsyncbundle` |
| sync verify | `bin/dgh sync verify $O/sync.zip` | 0 | Daily A1: check the bundle before applying. | `verifysyncbundle zip` |
| sync plan | `bin/dgh sync plan $O/sync.zip $O/sync-dest` | 0 or 1 | Daily A1: preview what apply changes. | `previewsyncbundle zip` |

### What the mock data contains

See the header of `tools/make-mock.py`. In short: 12 Print_Request records built on the masked T001 sample's structure (all 12 pass the engagement pre-flight), three broken records (malformed, over-length address, 63-digit scanline), a 3-template baseline/candidate corpus in XML, PDF, PostScript and text with known differences (T002 changed, T003 address block moved by 30 points and an extra page), Liberty and HTTP access logs with 6017, CWNEN1000E, 401/403 and corrBatchJob lines, fast and slow job logs, a Post_Batch log with robocopy 16, a PROD 4.6-shaped job-history CSV, PFISH folders in every reconcile state, and a Jira export.

### When a command fails on real data but passes here

The tool works, so the difference is the input or the environment. Check, in order:

1. `dgh doctor`: Python, lxml, the release check, and the workspace in use.
2. The path exists and is the kind the command wants (file or folder). Since 1.1.7 these mistakes give a one-line message naming the fix.
3. `DGH_MASK_SALT` is set for `pf mask` and `gate`.
4. The workspace paths in `workspace.toml` exist on this machine (`corpus/baseline` and `corpus/candidate` are gitignored and must be filled locally).
5. Run the same command on the matching mock input. If the mock passes, send the masked failing input and the `$O/logs/<step>.txt` from smoke-all.


## Not verified

I ran 77 of the 90 aliases against the 1.1.7 mock data in a scratch workspace, in each of bash 5, zsh 5 and PowerShell 7.4 on Linux (83 runs per shell), and every exit code matched the expected exit in section 3. The missing-argument reminder (exit 2) was checked the same way. I ran 6 more by hand in bash: `preflighttemplateinput`, `comparetemplatewithbaseline`, `markcasepassed`, `markcasefailed`, `markcaseapproveddifference` and `applysyncbundle`.

These were not tested:
- `startday`, `endday`, `checkdevports`, `runtoolkitselftest`, `makemockdata`, `smoketestallcommands` and `rundghflow`. They wrap flows and tools that already exist in 1.1.7, and the expansions were checked with `-h`
- Windows PowerShell 5.1, the jumpbox, and the CloudPC WSL
- real DEV data
