# Every dgh command, with valid arguments, against mock data

16 December 2026 · docgenhandler 1.1.7

Each line below is a command that `tools/smoke-all.py` runs and checks. Use it as a copy-and-paste reference: swap the mock paths for real ones when you work on real files (on the jumpbox only).

## Setup (once per machine)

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

| Step | Command (zsh; in PowerShell use `$M`, `$O`, `$R`, `$W` the same way and `dgh` for `bin/dgh`) | Expected exit |
| --- | --- | --- |
| doctor | `bin/dgh doctor` | 0 or 1 |
| selftest | `bin/dgh selftest` | 0 |
| ws show | `bin/dgh ws show` | 0 |
| ws init | `bin/dgh ws init $O/ws-new --name Mock --deadline 2026-12-31` | 0 |
| xml validate | `bin/dgh xml validate $M/xml/PR_001.xml $M/xml/PR_002.xml` | 0 |
| xml validate (broken) | `bin/dgh xml validate $M/xml-broken/PR_bad_unclosed.xml` | 1 |
| xml diff | `bin/dgh xml diff $M/corpus/baseline/T002/T002_request.xml $M/corpus/candidate/T002/T002_request.xml` | 1 |
| xsl lint | `bin/dgh xsl lint $R/examples/xpkit/xslt/v46_index_to_v234.xsl` | 0 or 1 |
| xsl run | `bin/dgh xsl run $R/examples/xpkit/xslt/v46_index_to_v234.xsl $R/examples/xpkit/outputs/v46/POL-1002.xml $O/xsl-out.xml` | 0 |
| normalize | `bin/dgh normalize $M/records/PR_001.json $O/normalized.xml` | 0 |
| pf validate | `bin/dgh pf validate $M/xml -r $O/pf-validate` | 0 or 1 |
| pf validate (broken) | `bin/dgh pf validate $M/xml-broken -r $O/pf-validate-broken` | 1 |
| pf profile A | `bin/dgh pf profile $M/xml -o $O/profile-a.json` | 0 |
| pf profile B | `bin/dgh pf profile $M/xml-broken/PR_long_field.xml -o $O/profile-b.json` | 0 |
| pf profile-diff | `bin/dgh pf profile-diff $O/profile-a.json $O/profile-b.json` | 0 or 1 |
| pf infer-xsd | `bin/dgh pf infer-xsd $M/xml -o $O/inferred.xsd` | 0 |
| pf normalize | `bin/dgh pf normalize $M/xml -o $O/pf-normalized` | 0 |
| pf split | `bin/dgh pf split $M/xml-batch/Policy_Print_batch.xml -o $O/split` | 0 |
| pf mask | `bin/dgh pf mask $M/xml -o $O/masked --salt mock-salt-123` | 0 |
| pf transform | `bin/dgh pf transform $R/examples/xpkit/outputs/v46 --xslt $R/examples/xpkit/xslt/v46_index_to_v234.xsl -o $O/transformed` | 0 |
| pf diff | `bin/dgh pf diff $M/corpus/baseline/T002/T002_request.xml $M/corpus/candidate/T002/T002_request.xml` | 1 |
| pf verify (pdf, ps, txt) | `bin/dgh pf verify $M/corpus/baseline $M/corpus/candidate -r $O/pf-verify` | 1 |
| pf words | `bin/dgh pf words $M/corpus/candidate/T003/T003_letter.pdf --page 1` | 0 |
| pf manifest create | `bin/dgh pf manifest create $M/corpus/baseline $O/manifest.json` | 0 |
| pf manifest check | `bin/dgh pf manifest check $M/corpus/baseline $O/manifest.json` | 0 |
| pf regress | `bin/dgh pf regress --inputs $R/examples/xpkit/inputs --v46 $R/examples/xpkit/outputs/v46 --v234 $R/examples/xpkit/outputs/v234 -c $R/examples/xpkit/xpkit.config.json -r $O/pf-regress` | 0 or 1 |
| pf explain | `bin/dgh pf explain VF013` | 0 |
| compare | `bin/dgh compare $M/corpus/baseline $M/corpus/candidate --out $O/compare` | 1 |
| engine compose A | `bin/dgh engine compose $R/examples/xpkit/xslt/v46_index_to_v234.xsl $R/examples/xpkit/outputs/v46 --out $O/engine-a` | 0 |
| engine compose B | `bin/dgh engine compose $R/examples/xpkit/xslt/v46_index_to_v234.xsl $R/examples/xpkit/outputs/v46 --out $O/engine-b` | 0 |
| engine parity | `bin/dgh engine parity $O/engine-a $O/engine-b --out $O/engine-parity` | 0 |
| data synth | `bin/dgh data synth $M/xml/PR_001.xml --out $O/synth --count 5` | 0 |
| data inject | `bin/dgh data inject $M/corpus/baseline --out $O/injected --count 2` | 0 |
| data scenarios | `bin/dgh data scenarios $M/xml/PR_001.xml --xpath //Jurisdiction --out $O/scenarios` | 0 |
| data lab-corpus | `bin/dgh data lab-corpus $O/lab` | 0 |
| data lab-inject | `bin/dgh data lab-inject $O/lab --seed 7` | 0 |
| data lab-round | `bin/dgh data lab-round $O/lab2 --seed 7` | 0 |
| map scaffold | `bin/dgh map scaffold $M/xml/PR_001.xml --out $O/map.csv` | 0 |
| map apply | `bin/dgh map apply $O/map.csv $M/xml/PR_002.xml --out $O/mapped` | 0 or 1 |
| map coverage | `bin/dgh map coverage $O/map.csv $M/xml` | 0 or 1 |
| migrate plan | `bin/dgh migrate plan` | 0 |
| inventory import | `bin/dgh inventory import $W/samples/likely_active_docs.csv --out $O/inventory.csv` | 0 |
| author compile | `bin/dgh author compile $R/examples/ccm/CLAIM_ACK.txt $O/CLAIM_ACK.xml` | 0 |
| design lint | `bin/dgh design lint $R/examples/ccm/CLAIM_ACK.xml` | 0 |
| design inspect | `bin/dgh design inspect $R/examples/ccm/CLAIM_ACK.xml` | 0 |
| design preview | `bin/dgh design preview $R/examples/ccm/CLAIM_ACK.xml $R/examples/ccm/records/C1001.xml` | 0 |
| compose | `bin/dgh compose $R/examples/ccm/CLAIM_ACK.xml $R/examples/ccm/records --out $O/composed` | 0 or 1 |
| respond new | `bin/dgh respond new $R/examples/ccm/CLAIM_ACK.xml $R/examples/ccm/records/C1001.xml --store $O/cases` | 0 |
| tracker init | `bin/dgh tracker init $O/tracker --templates T001-T003` | 0 |
| tracker status | `bin/dgh tracker status $O/tracker --report $O/compare/parity.json --out $O/tracker-status` | 0 or 1 |
| defects check | `bin/dgh defects check $W/tracker` | 0 or 1 |
| matrix add | `bin/dgh matrix add --template T001 --workflow batch --scenario policy-print --environment DEV` | 0 |
| matrix list | `bin/dgh matrix list` | 0 |
| matrix check | `bin/dgh matrix check` | 0 or 1 |
| matrix coverage | `bin/dgh matrix coverage` | 0 |
| audit plan | `bin/dgh audit plan $R/examples/audit/demo.toml` | 0 |
| audit run A | `bin/dgh audit run $R/examples/audit/demo.toml --out $O/audit-a --quiet` | 0 or 1 |
| audit run B | `bin/dgh audit run $R/examples/audit/demo.toml --out $O/audit-b --quiet` | 0 or 1 |
| audit diff | `bin/dgh audit diff $O/audit-a/report.json $O/audit-b/report.json` | 0 or 1 |
| audit demo | `bin/dgh audit demo` | 0 or 1 |
| ops logscan (liberty) | `bin/dgh ops logscan $M/logs/liberty` | 1 |
| ops logscan (post-batch) | `bin/dgh ops logscan $M/logs/postbatch` | 1 |
| ops reconcile | `bin/dgh ops reconcile --input $M/pfish/input --archive $M/pfish/archive --output $M/pfish/output --all` | 1 |
| timings jobs (logs) | `bin/dgh timings jobs $M/logs/jobs --source logs --out $O/timings-logs` | 0 |
| timings jobs (csv) | `bin/dgh timings jobs $M/jobhistory/prod46_jobhistory.csv --source csv --job-col JOB_ID --doc-col DOCUMENT_ID --template-col TEMPLATE --start-col START_TIME --end-col END_TIME --out $O/timings-csv` | 0 |
| timings compare | `bin/dgh timings compare $M/logs/jobs --source logs --slow J200 --fast J100 --deploys $M/deploys.csv --out $O/timings-compare` | 0 or 1 |
| jira summary | `bin/dgh jira summary $M/jira/core_technology_mock.csv` | 0 |
| log | `bin/dgh log --kind note 'smoke test entry'` | 0 |
| snapshot | `bin/dgh snapshot` | 0 |
| standup | `bin/dgh standup` | 0 |
| today | `bin/dgh today --ascii --no-color` | 0 |
| dash | `bin/dgh dash --ascii --no-color` | 0 |
| gate | `bin/dgh gate --count 6 --out $O/gate` | 0 or 1 |
| flow list | `bin/dgh flow list` | 0 |
| flow case (dry run) | `bin/dgh flow --dry-run case TEMPLATE=T001 WORKFLOW=batch SCENARIO=policy-print` | 0 |
| tools list | `bin/dgh tools list` | 0 |
| tools run xml-peek | `bin/dgh tools run xml-peek $M/xml-batch/Policy_Print_batch.xml --count 2` | 0 |
| sync pack | `bin/dgh sync pack --out $O/sync.zip` | 0 |
| sync verify | `bin/dgh sync verify $O/sync.zip` | 0 |
| sync plan | `bin/dgh sync plan $O/sync.zip $O/sync-dest` | 0 or 1 |

## What the mock data contains

See the header of `tools/make-mock.py`. In short: 12 Print_Request records built on the masked T001 sample's structure (all 12 pass the engagement pre-flight), three broken records (malformed, over-length address, 63-digit scanline), a 3-template baseline/candidate corpus in XML, PDF, PostScript and text with known differences (T002 changed, T003 address block moved by 30 points and an extra page), Liberty and HTTP access logs with 6017, CWNEN1000E, 401/403 and corrBatchJob lines, fast and slow job logs, a Post_Batch log with robocopy 16, a PROD 4.6-shaped job-history CSV, PFISH folders in every reconcile state, and a Jira export.

## When a command fails on real data but passes here

The tool works, so the difference is the input or the environment. Check, in order:

1. `dgh doctor`: Python, lxml, the release check, and the workspace in use.
2. The path exists and is the kind the command wants (file or folder). Since 1.1.7 these mistakes give a one-line message naming the fix.
3. `DGH_MASK_SALT` is set for `pf mask` and `gate`.
4. The workspace paths in `workspace.toml` exist on this machine (`corpus/baseline` and `corpus/candidate` are gitignored and must be filled locally).
5. Run the same command on the matching mock input. If the mock passes, send the masked failing input and the `$O/logs/<step>.txt` from smoke-all.
