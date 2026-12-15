# Jumpbox workspace and moving files between CloudPC and jumpbox

13 December 2026 · for a zsh/WSL2 user who has to work in PowerShell on the jumpbox

Two parts: **A** gets files across, **B** makes the jumpbox feel like your WSL shell. Shell markers: `PS>` is PowerShell on the jumpbox, `CPC-PS>` is PowerShell on the CloudPC, `WSL$` is zsh in WSL on the CloudPC.

**Before anything moves, check what may move.** Code, configs, runbooks, synthetic and masked samples, and timing reports without customer values may go in either direction. Customer documents, raw inputs (`samples/raw/`), production payloads and logs containing policy data stay on the jumpbox unless the client's data-handling rule says otherwise. The jumpbox → CloudPC direction is the one that needs care.

---

## Part A. Getting files across

Try them in this order. Each says when it applies, how to check it, and what it is in Linux terms.

### A1. RDP drive redirection (best if you reach the jumpbox by RDP from the CloudPC)

This works like an `sshfs` mount: the CloudPC's drive appears inside the jumpbox session as `\\tsclient\C`.

**GUI, once, on the CloudPC:**
1. Open **Remote Desktop Connection** (`mstsc`). Click **Show Options**, then the **Local Resources** tab.
2. Under *Local devices and resources*, click **More...**. Expand **Drives**, tick **C:**, click **OK**.
3. **General** tab: **Save As...** `C:\work\jumpbox.rdp`, so the setting sticks. Connect.

If you connect through the Windows App or Azure Virtual Desktop instead of `mstsc`, drive redirection is decided by the admin. Go to the check below.

**Check, on the jumpbox:**
```
PS>  Test-Path \\tsclient\C\work
```
`True` means it works. `False` means the policy blocks it; use A2.

**Use it** (create `C:\work\outbox` and `C:\work\inbox` on both machines once):
```
PS>  xpull                                   # CloudPC outbox -> jumpbox C:\work\inbox   (from scripts\xp-tools.ps1)
PS>  xpush                                   # jumpbox C:\work\outbox -> CloudPC inbox
WSL$ ls /mnt/c/work/inbox                     # it's now in WSL too
```
`xpull`/`xpush` work like `rsync -r --update`: new or newer files only, timestamps kept, nothing deleted. They use plain PowerShell because robocopy fails when it **reads from** `\\tsclient` on this jumpbox (`ERROR 31 ... device not functioning`, seen 2026-12-14). Without xp-tools: `Copy-Item \\tsclient\C\work\outbox\* C:\work\inbox\ -Recurse -Force`.
Keep `C:\work\inbox` and `C:\work\outbox` as real folders on the CloudPC; put WSL links in `~` only (`ln -sfn /mnt/c/work/inbox ~/inbox`), never inside `/mnt/c/work`.

### A2. A share both machines can reach

Use this when RDP redirection is blocked, or when the two sessions are not nested.

**Check** from both sides:
```
PS>      Test-Path \\<share>\<you>
CPC-PS>  Test-Path \\<share>\<you>
```
Use your personal or project folder on a share listed in the environment reference; ask which one is approved.

Copy the same way as A1. The toolkit already has a share mirror that skips data folders and journals:
```
PS>  .\scripts\sync.ps1 -To \\<share>\<you>\docgenhandler -WhatIf        # dry run, like rsync -n
PS>  .\scripts\sync.ps1 -To \\<share>\<you>\docgenhandler
```

**From WSL**, mount the share (like an NFS or CIFS mount):
```
WSL$ sudo mkdir -p /mnt/xfer && sudo mount -t drvfs '\\<share>\<you>' /mnt/xfer
WSL$ rsync -av --update ~/work/docgenhandler/ /mnt/xfer/docgenhandler/ --exclude .venv --exclude .git --exclude 'engagements/*/reports' --exclude 'samples/raw'
```

### A3. Git through a bare repo on the share (best for the code itself)

Same idea as a git remote on a server, using a folder instead.
```
WSL$ git init --bare /mnt/xfer/docgenhandler.git            # once
WSL$ cd ~/work/docgenhandler && git remote add xfer /mnt/xfer/docgenhandler.git && git push xfer main
PS>  git clone \\<share>\<you>\docgenhandler.git C:\work\docgenhandler     # once, then: git pull
```
Then it is `git push` on one side and `git pull` on the other. Engagement edits travel only if you commit them. `.gitignore` already keeps reports, raw samples and secrets out.

### A4. The sealed zip (`dgh sync`), whenever you can move one file

Any channel works: A1, A2, Teams or OneDrive if the client allows it. It also merges the journal, which the mirrors deliberately skip.
```
WSL$ dgpack                          # = dgh sync pack --out ~/dgh-sync-latest.zip
PS>  dgunpack C:\work\inbox\dgh-sync-latest.zip     # verify hashes, then apply
```
See `runbooks/daily/04-sync-machines.md`.

### A5. Small things: text, a command, a log excerpt

- **RDP clipboard:** copy/paste works for text, and for files if the policy allows file clipboard. It is slow and can fail on large files, so it's fine for a CSV or a script; use A1 or A2 for folders.
- **Line endings:** files from Windows reach WSL with CRLF. `dos2unix file` (or `sed -i 's/\r$//' file`) before running them as shell scripts. `dgh` tolerates either.

### A6. scp / rsync over SSH (only if the jumpbox runs OpenSSH)

```
CPC-PS>  Test-NetConnection <jumpbox> -Port 22
```
If `TcpTestSucceeded : True` and you have an account, then from WSL: `rsync -av -e ssh ~/work/outbox/ <you>@<jumpbox>:C:/work/inbox/`. Most locked-down jumpboxes don't allow this. Don't ask for it to be enabled just for convenience.

**"Remote to remote" in one line:** the most efficient path is a channel both remotes reach directly: a share (A2/A3) or the nested RDP drive (A1). Avoid routing through your laptop.

---

## Part B. A WSL-like workspace on the jumpbox

Assume no admin rights. Install nothing the client hasn't approved; where a step needs software, check first, and ask if it's missing.

### B1. See what you have (2 min)
```
PS>  $PSVersionTable.PSVersion
PS>  foreach ($c in 'pwsh','wt','git','py','python','code','just','make','winget','scoop') {
       $x = Get-Command $c -ErrorAction SilentlyContinue
       '{0,-7} {1}' -f $c, $(if ($x) { $x.Source } else { '-' }) }
PS>  whoami /groups | Select-String 'Administrators'
```
- `PSVersion 5.1` is Windows PowerShell; `7.x` is PowerShell 7 (`pwsh`). Everything below works in both, and 7 is nicer.
- `git` present means Git for Windows, which brings real `grep`, `sed`, `awk`, `less` and `ssh` (B4).
- No `Administrators` line: stick to per-user steps.

### B2. Terminal (GUI)

If **Windows Terminal** (`wt`) is there: **Settings → Startup → Default profile → PowerShell** (or PowerShell 7). Pick a font size you like under **Profiles → Defaults → Appearance**. Then:
- `Ctrl+Shift+T`: new tab.
- `Alt+Shift+D`: split pane, like tmux.
- `Ctrl+Shift+F`: search the scrollback.

If **Git Bash** exists, add it as a profile: **Settings → Add a new profile → New empty profile**, Command line `"C:\Program Files\Git\bin\bash.exe" -l -i`, starting directory `C:\work`. That gives you a real bash next to PowerShell for text work.

### B3. Same layout as WSL
```
PS>  New-Item -ItemType Directory -Force C:\work, C:\work\inbox, C:\work\outbox, C:\work\evidence, C:\temp\dev-slow | Out-Null
```
`C:\work\docgenhandler` matches `~/work/docgenhandler`, so commands and runbooks read the same with `/` swapped for `\`.

Get the repo by A3 (git clone), or unzip the release:
```
PS>  Expand-Archive C:\work\inbox\docgenhandler-1.1.4.zip C:\work\
PS>  cd C:\work\docgenhandler; .\scripts\setup.ps1          # venv, lxml, doctor, tests
```
**Expect:** `tree matches release 1.1.4` and `OK` from the tests.

### B4. Your profile: zsh habits in PowerShell (5 min)
```
PS>  if (-not (Test-Path $PROFILE)) { New-Item -ItemType File -Force $PROFILE | Out-Null }
PS>  Add-Content $PROFILE '. C:\work\docgenhandler\scripts\dgh-profile.ps1'
PS>  Add-Content $PROFILE '. C:\work\docgenhandler\scripts\jumpbox-profile.ps1'
PS>  . $PROFILE
```
`$PROFILE` is your `~/.zshrc`; `. $PROFILE` is `source ~/.zshrc`. If it refuses with "running scripts is disabled", run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` (per user, no admin). If policy blocks even that, start PowerShell with `powershell -ExecutionPolicy Bypass` and tell the platform owner.

**What `scripts/jumpbox-profile.ps1` gives you:**

| zsh habit | On the jumpbox |
|---|---|
| Ctrl+A/E/K/U/W, Ctrl+R | the same (emacs keys, reverse history search) |
| Tab cycles a menu | `MenuComplete` on Tab |
| type a prefix, then Up | prefix history search |
| `grep`, `sed`, `awk`, `head`, `tail`, `wc`, `less`, `diff`, `cut`, `uniq`, `xargs` | the real GNU tools from Git for Windows, if installed; otherwise use `Select-String` (see the field guide table) |
| `sort`, `find` (GNU) | `gsort`, `gfind`. The plain names stay Windows tools so Windows scripts don't break |
| `ll`, `which`, `touch`, `mkcd`, `..`, `...`, `open`, `env` | `ll`, `which`, `touch`, `mkcd`, `..`, `...`, `open`, `envs` |
| `hash -d` / zoxide | `j dgh`, `j ev`, `j tmp`; `j` alone lists the marks. Edit `$Marks` in the file |
| `history \| grep x` | `hist x` (searches the saved history across sessions) |
| `export DGH_MASK_SALT=...` | `dgsalt` prompts for it and keeps it for this session only, never in a file |
| prompt with git branch | `user@HOST ~\path (branch)` |
| `dgh`, `dgday`, `dgv`, `dgpack`... | same names, from `dgh-profile.ps1` |

### B5. make and just on the jumpbox

`just` reads the same `justfile`. On Windows it runs recipes in PowerShell, so `just guide`, `just timings ...` and the others behave as in WSL. If `just` is missing and you may add per-user tools:
1. Download `just-<version>-x86_64-pc-windows-msvc.zip` from the official GitHub releases page of `casey/just`.
2. Put `just.exe` in `C:\Users\<you>\bin`.
3. Add that folder to your user PATH:
   ```
   PS>  [Environment]::SetEnvironmentVariable('Path', [Environment]::GetEnvironmentVariable('Path','User') + ";$HOME\bin", 'User')
   ```
   Open a new terminal (like re-reading `~/.zprofile`), then check with `just --version`.

Without `just` or `make`, call the flow directly; it is what both run: `dgh flow timings EVIDENCE=... SOURCE=logs`.

### B6. Git and line endings (once)
```
PS>  git config --global core.autocrlf false
PS>  git config --global user.name "<your name>"; git config --global user.email "<work email>"
```
Keeping LF in the repo makes files hash the same on both machines. The release check accepts CRLF anyway.

### B7. Daily loop across the two machines
```
CPC (WSL)                                     Jumpbox (PS)
-----------------------------------------     -----------------------------------------
git commit / dgpack -> outbox              -> git pull / dgunpack C:\work\inbox\...
                                              collect evidence -> C:\temp\dev-slow\<stamp>
                                              xpush evidence -> \\tsclient\C\work\inbox
analyse in WSL: dgh timings, grep, awk     <-
dgh log --kind run "..."                      dgh log ...    (journals merge via dgh sync)
```
Rule of thumb: **collect on the jumpbox, analyse wherever you're fastest**. For you that's WSL, as long as the evidence is allowed to leave the jumpbox (see the top of this page). If it isn't, analyse on the jumpbox. Every `dgh` command and the GNU tools from B4 work there too.
