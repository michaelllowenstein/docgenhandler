# docgenhandler build-from-scratch runbook

13 December 2026 · docgenhandler 1.1.4

## Purpose and end state

This runbook takes a clean machine (laptop WSL, jumpbox or CloudPC) to a working, tested `dgh`, configured for the AAA Life engagement and able to sync with the other machines. The first time takes about 40 minutes, most of it on step 7 (configuration). A second machine takes about 10.

When you finish you will have:

- the repo at a fixed path (`C:\work\docgenhandler` on Windows, `~/work/docgenhandler` in WSL)
- a `.venv` with lxml (and pypdf if available), and `dgh` working through the launchers
- `dgh doctor` clean for the required parts and the test suite passing (135 tests)
- the AAA Life workspace configured: deadline, scope, pre-flight rules, schema, mapping, Jira, matrix, audit
- a passing rehearsal gate, which proves the whole chain end to end on synthetic data
- the mask salt set for your user, and a sync path to the other machines

**Commentary.** Every stage below has a "Why" note. The toolkit never connects to xPression: it reads and writes files, runs read-only network checks, and records evidence. So you can build it anywhere, and nothing in this runbook changes DEV.

---

## 1. Prerequisites

| Item | Detail | Required | Why |
|---|---|---|---|
| Python | 3.11 to 3.13, 64-bit. Windows: `py -3 --version` | Yes | The code uses `tomllib` (3.11+). 3.12 is the safest choice on Windows |
| lxml | 5 or newer (binary wheel, no compiler) | Yes | XML parsing, XSD, XSLT, C14N. The only hard dependency |
| pypdf | 4 or newer | No | PDF page counts and text when Poppler is missing |
| Poppler (`pdftotext`, `pdfinfo`, `pdffonts`) | any recent | No | Richer PDF compare (fonts, raster). Usually present in WSL, rarely on Windows |
| Java | 21 | No | Only for comparing against the Semeru 21 parser behaviour by hand |
| Disk | 200 MB plus your corpus | Yes | Reports and corpora grow; keep them on a local disk, not a share |
| Access | VPN, read access to the DEV shares and logs, the jumpbox | For real work | The audit and batch reconcile read these paths |

**Why so few dependencies.** The jumpbox may have no internet and no admin rights. One binary wheel (lxml) can be carried in on a USB-free path (a wheelhouse zip), and everything else is standard library.

## 2. Get the source

Pick one. All three give the same files.

```
PS>   Expand-Archive \\<where you saved it>\docgenhandler-1.1.4.zip C:\work\
WSL$  mkdir -p ~/work && cd ~/work && unzip /mnt/c/work/docgenhandler-1.1.4.zip
WSL$  git clone docgenhandler-1.1.4.bundle ~/work/docgenhandler          # keeps the git history
```

When a GitHub repository is attached later: `git remote set-url origin <url>` then `git push -u origin main` from the bundle clone.

**Why the bundle.** A git bundle is a single file that carries the full history. On a machine with git but no network, it is the cleanest way to get a real checkout that can later push and pull.

Check the tree:

```
dir C:\work\docgenhandler            (or ls ~/work/docgenhandler)
```

Expect `docgenhandler/ engagements/ runbooks/ scripts/ tests/ tools/ examples/ bin/ dgh.cmd dgh.ps1 pyproject.toml README.md`.

**Updating an existing folder to a newer release.** Extract with overwrite, otherwise new files land beside old ones and the tree is half updated (the symptom is `invalid choice: 'flow'` from make or just):

```
WSL$  cd ~/work && unzip -o docgenhandler-1.1.4.zip
PS>   Expand-Archive -Force docgenhandler-1.1.4.zip C:\work\
WSL$  cd ~/work/docgenhandler && git pull ../docgenhandler-1.1.4.bundle main     # bundle clones
```

For an existing folder, `runbooks/UPDATE.md` is the full procedure (`scripts/update-in-place.sh` keeps your engagement edits and backs up what it replaces). Then `dgh doctor` (or `make doctor-tree`, `just doctor-tree`). From 1.1.0 every release carries `RELEASE.json`, and doctor lists any code file that does not match it.

**When git and the zip disagree.** If, after extracting, `git status` shows many modified or untracked files, the folder's git history is not the release's (for example a repo you started yourself). Do not mix the two. Make a clean side-by-side clone, then carry over only what you changed on purpose:

```
WSL$  cd ~/work && mv docgenhandler docgenhandler.old
WSL$  git clone docgenhandler-1.1.4.bundle docgenhandler && cd docgenhandler
WSL$  scripts/setup.sh                                     # new .venv, doctor, tests
WSL$  diff -ru engagements ../docgenhandler.old/engagements | less     # copy back your own edits
```

`dgh doctor` also lists engagement files that differ from the shipped defaults. That is normal once you work in the engagement. The test suite reads its own frozen copy (`tests/fixtures/aaalife`), so those edits never fail the tests.

## 3. Create the virtual environment and install

Online:

```
PS>   cd C:\work\docgenhandler
PS>   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
WSL$  cd ~/work/docgenhandler && scripts/setup.sh
```

Offline jumpbox: on any machine with internet, build a wheelhouse that matches the jumpbox Python version, copy it across, then point setup at it:

```
WSL$  scripts/wheels.sh ~/dgh-wheels 3.12          # downloads win_amd64 wheels: lxml, pypdf, setuptools, wheel
PS>   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Wheels C:\dgh-wheels
```

What setup does, in order: checks Python 3.11+, creates `.venv`, installs lxml and pypdf, installs docgenhandler in editable mode (so `.venv\Scripts\dgh.exe` exists and edits to the source take effect without reinstalling), runs `dgh doctor`, runs the test suite.

**Why a venv.** It keeps the toolkit's lxml separate from whatever Python the jumpbox already has, and deleting `.venv` is a complete uninstall.

**Why editable.** You will change configs and occasionally code during the migration. Editable means no rebuild step between a fix and using it.

## 4. Pick how you will type `dgh`

Three equivalent ways, from the repo root:

```
PS>   .\dgh.ps1 --version
cmd>  dgh.cmd --version
WSL$  bin/dgh --version
```

Expect `docgenhandler 1.1.4`. The launchers use `.venv` when it exists and fall back to `py -3` or `python`, and they work even if the editable install failed.

To type short commands from anywhere, load the helpers in your shell profile:

```
PS>   notepad $PROFILE        # add:  . C:\work\docgenhandler\scripts\dgh-profile.ps1
WSL$  echo 'source ~/work/docgenhandler/scripts/dgh-aliases.sh' >> ~/.bashrc
```

That gives `dgh`, `dgday`, `dgv`, `dgdiff`, `dgl`, `dgcase`, `dgset`, `dgpend`, `dgpack`, `dgunpack`, `dgcd` (see [FIELD-GUIDE.md](FIELD-GUIDE.md)).

## 5. Check the toolchain

```
dgh doctor
```

Read it line by line:

| Line | Need | If missing |
|---|---|---|
| `python ... lxml` | yes | rerun setup; on the jumpbox use the wheelhouse |
| `pdfinfo`, `pdftotext`, `pdffonts` | no | PDF checks fall back to pypdf; font checks (VF007) are skipped |
| `java`, `javac` | no | nothing in daily use needs them |
| `xmllint`, `xsltproc` | no | lxml does the same work |
| `fonts=N` | info | the font fingerprint is stored in every compare report so a font difference between machines is visible |

**Why it matters.** Every comparison report records this environment. When two machines disagree on a page count, the first thing to compare is their `doctor` output.

## 6. Run the tests

```
.venv\Scripts\python -m unittest discover -s tests -t .        (Windows)
.venv/bin/python -m unittest discover -s tests -t .            (WSL)
```

Expect `Ran 135 tests ... OK`, possibly `(skipped=N)` where Poppler, reportlab or openssl are missing. Any failure or error means the build is not usable: stop and see section 12.

**What the tests cover.** The original docgenplus, CCM lab and audit suites (60 tests, unchanged), plus 75 for the new modules: the xpkit sample results (7 errors and 2 warnings on the bad file, the v4.6 vs v23.4 findings), the inferred XSD accepting the real masked sample, deterministic masking, mapping round-trip of the real sample with zero differences, matrix status rules, journal and snapshot behaviour, sync tamper detection and journal merge, log signatures, batch reconcile states and the rehearsal gate. They write only to temporary folders.

## 7. Configure the engagement workspace

The AAA Life workspace ships configured in `engagements/aaalife/`. Walk through each file once, because every value marked `CONFIRM` is an assumption that changes results.

```
dgh ws show
```

Every path should be `ok` except `baseline` and `candidate` (real outputs, added on the jumpbox only).

### 7.1 `workspace.toml`: deadline, scope, paths, gates

- `deadline = "2026-12-31"`, `start = "2026-12-01"`: drive the countdown, burn-up and pace.
- `target_templates = 100` is marked CONFIRM. It is the denominator for "templates passing". Set it to the agreed in-scope count after S1 scoping (the document list suggests 32 families plus 81 to confirm).
- `[paths]` are relative so the same checkout works on every machine. Do not put absolute or share paths here.
- `jira = [...]`: the newest exports first. Replace them each morning (see the field guide).
- `[[gate]]` lists the eight promotion gates in order with their blockers.

**Why.** The dashboard, stand-up and migration plan all read this file. A wrong target or stale Jira file makes every number on the screen wrong in the same direction.

### 7.2 Mask salt (per user, never in a file)

```
PS>   setx DGH_MASK_SALT "<value from the team vault>"      (new shells pick it up)
WSL$  echo 'export DGH_MASK_SALT="<value>"' >> ~/.bashrc
```

**Why.** Masking is a keyed hash: the same salt on every machine makes the same policy number mask to the same value, so masked files from the laptop and the jumpbox still join. A different salt silently breaks those joins. A salt in git would let anyone reverse the masks by brute force.

### 7.3 `preflight.toml`: what "valid input" means

Open it and check:

- `record_xpath = "/Print_Requests/Print_Request"` and `record_id_xpath = "Header/Policy_Number"`: how a batch file splits into records.
- `[validate] xsd`: the inferred schema (7.4).
- `[[validate.fields]]`: max lengths. `Letter_Code` 50 and `Calculated/Scanline` 50 are CONFIRM. The real sample has a 63-character Scanline, so this one value decides whether every policy print is flagged.
- `[[rules]]`: XPath business rules (insured present, policy number consistent, riders warning).
- `[diff]`: fields ignored in XML comparison (GUID, `Current_Date_POP`, `Next_Debit_Date`).
- `[[mask]]`: which elements are personal data and how each is pseudonymised.

### 7.4 Schema

```
dgh pf infer-xsd engagements/aaalife/samples/*.masked.xml -o engagements/aaalife/schemas/print_request.inferred.xsd
dgh pf validate engagements/aaalife/samples/T001_policy.masked.xml
```

Expect a single error: XP014 Scanline length 63 > 50. That is the real finding, not a build problem.

**Why inferred.** The older `schemas/print_request.xsd` rejects the real export (`Element 'Header': This element is not expected`). The inferred one describes the samples you have. Elements seen in every sample are required, repeats are unbounded, and a repeat seen 77 times still only requires 1. Regenerate it when a new masked sample arrives and review the git diff.

### 7.5 Mapping, matrix, tracker, Jira, audit

- `mapping/print_request.scaffold.csv`: identity map of all 249 leaf paths, repeats marked `[]`. Edit target paths and transforms when the 23.4 shape differs.
- `tracker/validation-matrix.csv`: the matrix contract, starts empty. `tracker/defects.csv` and `inventory.csv`: client-only, start empty.
- `jira/*.csv`: the two exports from 9 and 11 December.
- `audit/dev.toml`: DEV hosts, ports, shares and log paths in `[vars]`, 30 read-only checks each tagged with its Jira key. `CONFIRM` values are warnings until the owner confirms them. No credentials: SQL uses `DGP_SQL_USER` / `DGP_SQL_PASSWORD` from the shell.

```
dgh audit plan engagements/aaalife/audit/dev.toml
dgh jira summary
dgh matrix check
```

### 7.6 A different engagement or TEST

```
dgh ws init engagements/aaalife-test --name "AAA Life TEST" --deadline 2026-12-31 --target 100
```

Copy `preflight.toml` and `rules.toml` across, then point commands at it with `--ws engagements/aaalife-test` or `DGH_WORKSPACE`. Keep TEST values out of the DEV workspace.

## 8. Prove the chain end to end (rehearsal gate)

```
dgh gate --count 100 --seed 1 --inject 21
```

This builds a synthetic baseline from the masked sample, injects 21 rehearsal defects into a candidate copy, pre-flights both, compares them, builds a tracker status and checks the rehearsal register. Read `reports/gate-rehearsal-*/summary.json`:

- `stages`: all six present.
- `preflight.by_code`: XP001, XP010, XP012, XP014, XP020 present. XP014 appears on every document because the sample's Scanline is copied into each.
- `worst: 2` is expected: some injected files are deliberately unparseable.

Then the two drills, which also double as checks of the audit and composition code:

```
dgh audit demo
dgh data lab-round reports/lab --count 48 --seed 1
```

**Why a rehearsal.** It proves the whole chain on data with known answers before the toolkit's output is used as client evidence. The rehearsal defects stay in `reports/` and never reach the matrix, defects or Jira.

## 9. First real data (jumpbox only)

```
PS>   copy \\<source>\policy.xml engagements\aaalife\samples\raw\T002_policy.xml
PS>   .\dgh.ps1 pf mask engagements\aaalife\samples\raw\T002_policy.xml -o engagements\aaalife\samples\T002_policy.masked.xml
PS>   .\dgh.ps1 pf validate engagements\aaalife\samples\T002_policy.masked.xml
```

Open the masked file, search for one real name and one real policy number, and confirm neither is there. `samples/raw/` is git-ignored and excluded from `dgh sync`: it never leaves the jumpbox.

## 10. Build a wheel (optional)

Only needed to install on a server that should not hold the repo.

```
.venv\Scripts\python -m pip wheel --no-deps -w dist .
```

Gives `dist\docgenhandler-1.1.4-py3-none-any.whl`. Note: a wheel install has the package but not `engagements/`, `tools/` or `runbooks/`. For daily work, use the repo checkout.

## 11. Place it on every machine and connect them

| Machine | Path | Shell | Holds real data | Sync method |
|---|---|---|---|---|
| Laptop | `~/work/docgenhandler` | WSL bash | No (masked and synthetic only) | git, or `dgh sync` zip |
| Jumpbox (prdxprjmp04) | `C:\work\docgenhandler` | PowerShell | Yes: `samples/raw`, `corpus/` | `dgh sync` zip, or `scripts\sync.ps1` to a share |
| CloudPC | `C:\work\docgenhandler` | PowerShell | Only if approved | `dgh sync` zip |

The jumpbox is shared production infrastructure (note the `prd` prefix). Keep to the DEV Designer profile there and keep the toolkit in your own folder.

First sync test, from the laptop to the jumpbox:

```
WSL$  bin/dgh log "sync test from laptop"
WSL$  bin/dgh sync pack --out /mnt/c/work/outbox/dgh-sync-latest.zip
PS>   .\dgh.ps1 sync verify C:\work\inbox\dgh-sync-latest.zip
PS>   .\dgh.ps1 sync apply  C:\work\inbox\dgh-sync-latest.zip .
PS>   .\dgh.ps1 standup | Select-String "sync test"
```

**Why a sealed zip.** It works through any channel that can move one file, the manifest catches truncation or tampering, and the journal is merged rather than overwritten, so entries made on both machines survive.

## 12. Build verification and sign-off

Tick each before using the toolkit for client evidence on this machine:

- [ ] `dgh --version` prints `docgenhandler 1.1.4`
- [ ] `dgh doctor` shows lxml
- [ ] tests: `Ran 135 tests ... OK`
- [ ] `dgh ws show`: all paths `ok` except baseline/candidate (or those too, on the jumpbox)
- [ ] `DGH_MASK_SALT` set, same value as the other machines (mask one test file on both, compare hashes)
- [ ] `dgh pf validate engagements/aaalife/samples/T001_policy.masked.xml` gives exactly one XP014
- [ ] `dgh gate` summary has all six stages
- [ ] one `dgh sync pack` / `verify` / `apply` round trip done to another machine
- [ ] jumpbox or CloudPC only: `dgh tools run env-reach` shows all targets open on VPN

Record it: `dgh log --kind decision "dgh 1.1.4 build verified on <machine>"`.

## 13. Troubleshooting and rollback

| Symptom | Cause | Fix |
|---|---|---|
| `py` or `python` not found | Python missing or not on PATH | install 3.12 with "Add to PATH", or use the full path in `dgh.cmd` |
| `No module named lxml` | venv not created or wrong Python | rerun setup; offline, check the wheelhouse matches the Python version (`cp312`) |
| `ExecutionPolicy` error on `.ps1` | script policy | `powershell -ExecutionPolicy Bypass -File ...` or use `dgh.cmd` |
| red `NativeCommandError` mentioning `BuildBackendWarning` (setup before 13 Dec) | Windows PowerShell 5.1 treats pip warnings on stderr as errors | fixed in `setup.ps1`: warnings print as text and only the exit code counts. Rerun setup |
| `CERTIFICATE_VERIFY_FAILED` in WSL while Windows pip works | a TLS-inspecting proxy whose root CA Windows trusts and WSL does not | `setup.sh` prints three fixes: `DGH_CA_BUNDLE=/mnt/c/certs/corp-root.cer scripts/setup.sh`, trust the CA in WSL with `update-ca-certificates`, or download Linux wheels from Windows and install offline. On Windows use `setup.ps1 -Cert <pem>` |
| `mask needs a secret salt` | `DGH_MASK_SALT` not set in this shell | set it (7.2), open a new shell |
| tests fail only on Windows with path errors | repo under a OneDrive or network path | move to `C:\work` |
| `dgh ws show` says missing | running outside the repo with no workspace | `cd` to the repo, or set `DGH_WORKSPACE` |
| colours print as `[32m` | old console | `dgh dash --ascii --no-color`, or use Windows Terminal |
| `dgh: error: argument cmd: invalid choice: 'flow'` from make or just | half-applied update: the new Makefile arrived but older `commands.py`/`cli.py` stayed (an unzip that did not overwrite) | `unzip -o` / `Expand-Archive -Force` the release over the folder, or `git pull` the bundle, then `dgh doctor`. From 1.1.0, make and just print the files that do not match the release |
| after extracting a release, `git status` shows many modified/untracked files, or `git pull` of the bundle says unrelated histories | the folder is a git repo with a different history than the release | side-by-side clone of the bundle (section 2, "When git and the zip disagree"), then copy back your engagement edits |
| `PermissionError: ... bin/dgh` or `Permission denied` running `bin/dgh` | exec bit lost (copied through Windows or a zip tool) | `chmod +x bin/dgh scripts/*.sh tools/*.sh`; `scripts/setup.sh` and `update-in-place.sh` do it too. make and just call `bash bin/dgh`, so they keep working |
| `sync verify` hash mismatch | file changed in transit | re-pack on the source and copy again; never apply a failing zip |

Rollback: delete `.venv` (complete uninstall of the Python side), re-extract the zip or `git checkout` a previous commit. Your evidence is in `engagements/aaalife/tracker/`, `journal/` and `reports/`; back those up before deleting a checkout.

## 14. Extending the toolkit

| You want to | Do this |
|---|---|
| add a small script | `dgh tools new --description "what it does" my-tool` then edit `tools/my-tool.py` (header comments make it show in `dgh tools list`) |
| add a pre-flight field or rule | edit `preflight.toml` (`[[validate.fields]]`, `[[rules]]`); no code change |
| add a log signature | `dgh ops logscan ... --pattern NAME=REGEX`, or add it to `SIGNATURES` in `docgenhandler/ops.py` |
| add a matrix rule | `docgenhandler/matrix.py` `check()` plus a test in `tests/test_handler.py` |
| add a command | a `cmd_*` function and parser lines in `docgenhandler/commands.py` |

After any code change: run the tests, then `dgh gate`, then commit and sync.
