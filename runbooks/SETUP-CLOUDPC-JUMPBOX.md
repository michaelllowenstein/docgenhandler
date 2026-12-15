# Finish the setup: CloudPC (WSL + Windows) and jumpbox

14 December 2026 · docgenhandler 1.1.4 · about 45 minutes, most of it on the jumpbox

Shell markers:
- `WSL$` is zsh in WSL on the CloudPC.
- `CPC-PS>` is PowerShell on the CloudPC's Windows side.
- `JB-PS>` is PowerShell on the jumpbox.

Every step gives **Expect** and **If not**. Nothing here touches DEV servers, shares or jobs.

## Target layout

```
CloudPC, WSL  ~/                           CloudPC, Windows  C:\work\
├── work/                                  ├── inbox\        from the jumpbox
│   ├── docgenhandler/   main repo (git)   ├── outbox\       to the jumpbox
│   ├── evidence/<date>/ analysis copies   ├── jumpbox.rdp   drive redirection on
│   └── scripts/         your own scripts  └── docgenhandler.old-20261214\   retired copy
├── tools/tk/
└── backups/

Jumpbox  C:\work\                          C:\temp\dev-slow\<stamp>\   investigation output
├── docgenhandler\   repo copy, .venv
├── inbox\  outbox\  evidence\<date>\
```

The repo is edited and committed in **WSL only**. The jumpbox gets copies (a release zip, then `dgh sync` zips). The Windows side of the CloudPC is only a mailbox.

---

## Part 1. CloudPC (about 15 min)

### 1.1 Back up what you have
```
WSL$ mkdir -p ~/backups && tar czf ~/backups/work-$(date +%Y%m%d-%H%M).tgz --exclude=.venv --exclude=__pycache__ -C ~ work
WSL$ ls -lh ~/backups/work-*.tgz | tail -1
```
**Expect:** a file of a few MB.

Your repo has files that are not in my releases: `wordkit.py`, `test_wordkit.py`, `samples/*.docx`, `docs/GUIDE.md`, `benchmarks/`, `examples/audit`, `examples/ccm`. This backup protects them. The update in 1.3 never deletes files.

### 1.2 Look at the current state
```
WSL$ cd ~/work/docgenhandler && git status --short | head -20 && git log --oneline -3
WSL$ bin/dgh --version && bin/dgh doctor | sed -n '/^dgh/,$p'
```
**Expect:** `docgenhandler 1.1.x`, then a `release` line.

**If not:** `missing ... tests/fixtures/...` means the 1.1.1 test fixtures never arrived. Step 1.3 adds them.

### 1.3 Update to 1.1.4 in place
Download `docgenhandler-1.1.4.zip` from the project into `C:\work\inbox`, then:
```
WSL$ cd ~/work/docgenhandler
WSL$ unzip -o -j /mnt/c/work/inbox/docgenhandler-1.1.4.zip docgenhandler/scripts/update-in-place.sh -d scripts/
WSL$ bash scripts/update-in-place.sh /mnt/c/work/inbox/docgenhandler-1.1.4.zip
```
**Expect:**
- `N file(s) updated, M added`;
- `kept your version of ... engagement file(s)` (information only);
- `tree matches release 1.1.4`;
- tests `OK`.

**If not:** a failing `test_wordkit` is yours, not part of the release. The backup of everything replaced is in `.dgh-backup/<stamp>.tgz`.

### 1.4 Remove duplicate runbooks (your copies use `_`, releases use `-`)
After the update both spellings exist. Check that yours hold nothing extra, then remove them:
```
WSL$ cd ~/work/docgenhandler/runbooks
WSL$ for f in *_*.md; do g="${f//_/-}"; [ -f "$g" ] && { cmp -s "$f" "$g" && echo "same: $f" || echo "DIFFERS: $f vs $g"; }; done
WSL$ for f in *_*.md; do g="${f//_/-}"; [ -f "$g" ] && cmp -s "$f" "$g" && { git rm -q "$f" 2>/dev/null || rm "$f"; }; done; ls
```
**Expect:** `same:` files are removed. `DIFFERS:` files stay, because the release has newer text, you edited them, or both.

**For each `DIFFERS:` file:** run `diff -u BUILD_FROM_SCRATCH.md BUILD-FROM-SCRATCH.md | less`. Lines starting with `+` are the release's newer text. Lines starting with `-` are what only your copy has. If you never edited it, remove the old copy with `git rm BUILD_FROM_SCRATCH.md`. If you did, keep your edits and tell me, so they can go into the release.

### 1.5 Commit
```
WSL$ cd ~/work/docgenhandler && git add -A && git commit -m "docgenhandler 1.1.4" && git log --oneline -1
```

### 1.6 zsh: load the shortcuts (fixed for zsh in 1.1.4)
Before 1.1.4, `dgh-aliases.sh` worked out its folder in a bash-only way. Under zsh it pointed at `/`, so the shortcuts ran the wrong path.
```
WSL$ grep -q dgh-aliases ~/.zshrc || cat >> ~/.zshrc <<'EOF'
export DGH_ROOT="$HOME/work/docgenhandler"
source "$DGH_ROOT/scripts/dgh-aliases.sh"
EOF
WSL$ exec zsh
WSL$ echo $DGH_ROOT && dgh --version
```
**Expect:** `/home/<you>/work/docgenhandler` and `docgenhandler 1.1.4`.

### 1.7 Retire the stale Windows-side copy
`C:\work\docgenhandler` is an older 1.0-era tree: no `flows.py`, no `RELEASE.json`, compiled by Windows Python 3.14. Keeping it invites "which copy am I running?" mistakes.
```
WSL$ cd /mnt/c/work && mv docgenhandler docgenhandler.old-20261214 && mkdir -p inbox outbox && ls
```
**Expect:** `docgenhandler.old-20261214  inbox  jumpbox.rdp  outbox`. Delete the old copy once the jumpbox works.

### 1.8 Confirm the RDP file redirects the C: drive
```
WSL$ iconv -f UTF-16 -t UTF-8 /mnt/c/work/jumpbox.rdp | grep -i drivestoredirect
```
**Expect:** `drivestoredirect:s:*` or a value containing `C:`.

**If not** (no line, or an empty value):
1. Open `C:\work\jumpbox.rdp` with **Edit** (right-click).
2. Go to **Local Resources**, then **More...**, then **Drives**, and tick **C:**.
3. Back on **General**, **Save**.

### 1.9 Stage everything the jumpbox needs
```
WSL$ cp /mnt/c/work/inbox/docgenhandler-1.1.4.zip /mnt/c/work/outbox/
WSL$ cd ~/work/docgenhandler && dgh sync pack --out /mnt/c/work/outbox/dgh-sync-latest.zip
```
**Expect:** the zip and `dgh-sync-latest.zip` in `C:\work\outbox`. The sync zip carries your engagement edits and journal; the release zip carries the code.

**Only if the jumpbox has no internet for pip** (you'll find out in 2.5): download Windows wheels for the jumpbox's Python version (step 2.4 shows it):
```
CPC-PS> py -m pip download --only-binary=:all: --platform win_amd64 --python-version 3.12 -d C:\work\outbox\wheels lxml pypdf setuptools wheel
```

Your own `~/work/scripts/` (`setupjumpbox.ps1`, `syncremote.ps1`, `buildwheels.ps1`, `dgh.ps1`) aren't part of this runbook; I haven't seen them. If they overlap with these steps, send them and I'll reconcile.

---

## Part 2. Jumpbox (about 30 min)

### 2.1 Connect with the saved RDP file and check the redirected drive
Double-click `C:\work\jumpbox.rdp` on the CloudPC. On the jumpbox, open PowerShell:
```
JB-PS> Test-Path \\tsclient\C\work\outbox
```
**Expect:** `True`.

**If not:** policy blocks drive redirection. Use a share both machines reach (`JUMPBOX-WORKSPACE.md` A2) and replace `\\tsclient\C\work` with that share below.

### 2.2 Folders
```
JB-PS> New-Item -ItemType Directory -Force C:\work, C:\work\inbox, C:\work\outbox, C:\work\evidence, C:\temp\dev-slow | Out-Null; Get-ChildItem C:\work
```

### 2.3 Bring the files over
```
JB-PS> Copy-Item \\tsclient\C\work\outbox\* C:\work\inbox\ -Recurse -Force
JB-PS> Get-ChildItem C:\work\inbox -Recurse | Select-Object FullName, Length
```
**Expect:** the release zip, `dgh-sync-latest.zip`, and `wheels\` if you made it.
Do not use robocopy to read **from** `\\tsclient`: on this jumpbox it fails with `ERROR 31 ... A device attached to the system is not functioning` (seen 2026-12-14), while `Copy-Item` and `Get-ChildItem` work. Once `scripts\xp-tools.ps1` is loaded, use `xpull` / `xpush` instead (plain PowerShell, copy new or newer files only, never delete).

### 2.4 See what the jumpbox has
```
JB-PS> $PSVersionTable.PSVersion
JB-PS> foreach ($c in 'py','python','git','pwsh','wt','just') { $x = Get-Command $c -ErrorAction SilentlyContinue; '{0,-7} {1}' -f $c, $(if ($x) { $x.Source } else { '-' }) }
JB-PS> py -3 --version
```
**Expect:** Python 3.11 or newer through `py`.

**If not:** with no Python, stop here and ask the platform owner for Python 3.12 (per user is fine). Everything else depends on it.

### 2.5 Unpack and set up
```
JB-PS> Expand-Archive -Force C:\work\inbox\docgenhandler-1.1.4.zip C:\work\
JB-PS> cd C:\work\docgenhandler
JB-PS> powershell -NoProfile -ExecutionPolicy Bypass -File scripts\setup.ps1
#      no internet for pip:   ... -File scripts\setup.ps1 -Wheels C:\work\inbox\wheels
#      TLS inspection error:  ... -File scripts\setup.ps1 -Cert C:\certs\corp-root.pem
```
**Expect:** `tree matches release 1.1.4` and `OK` at the end of the tests.

**If not:** a pip error mentioning SSL or certificates needs `-Cert`. If the error is about finding `lxml`, use `-Wheels`.

### 2.6 Bring over your engagement state and journal
```
JB-PS> .\dgh.cmd sync verify C:\work\inbox\dgh-sync-latest.zip
JB-PS> .\dgh.cmd sync plan   C:\work\inbox\dgh-sync-latest.zip .
JB-PS> .\dgh.cmd sync apply  C:\work\inbox\dgh-sync-latest.zip .
```
**Expect:** `verify` passes; `plan` lists your edited engagement files as `changed`.

**If not:** if `verify` fails, the zip was damaged in transit. Copy it again; never apply a failing zip.

### 2.7 Profile: zsh habits and dgh shortcuts
```
JB-PS> Set-ExecutionPolicy -Scope CurrentUser RemoteSigned      # per user, no admin; answer Y
JB-PS> if (-not (Test-Path $PROFILE)) { New-Item -ItemType File -Force $PROFILE | Out-Null }
JB-PS> Add-Content $PROFILE '. C:\work\docgenhandler\scripts\dgh-profile.ps1'
JB-PS> Add-Content $PROFILE '. C:\work\docgenhandler\scripts\jumpbox-profile.ps1'
JB-PS> . $PROFILE; j; dgh --version
```
**Expect:** the jump-mark table and `docgenhandler 1.1.4`. The prompt changes to `user@HOST ~\path`.

**If not:** if `Set-ExecutionPolicy` is refused by group policy, start sessions with `powershell -ExecutionPolicy Bypass` and tell the platform owner. If you also use `pwsh`, run the three `$PROFILE` lines again in it; it has its own profile file.

### 2.8 Terminal (GUI, optional but worth it)
If Windows Terminal is there:
1. Go to **Settings**, then **Startup**, then **Default profile**, and pick **Windows PowerShell** (or PowerShell 7).
2. Set **Starting directory** to `C:\work`.

If Git for Windows is installed:
1. **Add a new profile**.
2. Set the command line to `"C:\Program Files\Git\bin\bash.exe" -l -i`.

That gives you a bash tab.

### 2.9 Mask salt, then a last check
```
JB-PS> dgsalt                       # prompts; kept for this session only
JB-PS> dgh doctor; dgh flow list | Select-Object -First 5
JB-PS> just --version               # optional; JUMPBOX-WORKSPACE.md B5 if missing
```

### 2.10 Prove the return path
```
JB-PS> dgpack                                         # = dgh sync pack to $HOME\dgh-sync-latest.zip
JB-PS> Copy-Item $HOME\dgh-sync-latest.zip C:\work\outbox\
JB-PS> xpush                                          # or: Copy-Item C:\work\outbox\dgh-sync-latest.zip \\tsclient\C\work\inbox\
WSL$   dgh sync verify /mnt/c/work/inbox/dgh-sync-latest.zip && dgh sync plan /mnt/c/work/inbox/dgh-sync-latest.zip ~/work/docgenhandler
```
**Expect:** `verify` passes in WSL, and `plan` shows only the journal as `merge`.

---

## Daily from now on

| You want to | CloudPC (WSL) | Jumpbox (PowerShell) |
|---|---|---|
| send code or config changes | `git commit`, then `dgpack` into `/mnt/c/work/outbox/` | `xpull`, then `dgunpack C:\work\inbox\dgh-sync-latest.zip` |
| send evidence back | `dgh timings ...` on `/mnt/c/work/inbox/...` | collect to `C:\temp\dev-slow\...`, copy into `C:\work\outbox`, then `xpush` (logs: `xwindow ... -Label <name>` does both, masked) |
| a new release | `bash scripts/update-in-place.sh <zip>`, then commit | `Expand-Archive -Force <zip> C:\work\`, `scripts\setup.ps1`, then `dgunpack` the latest sync |

Evidence that contains customer data stays on the jumpbox unless the client's rule allows otherwise. Analyse it there with the same `dgh` commands.
