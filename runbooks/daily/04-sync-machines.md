# 04 Sync laptop, jumpbox and CloudPC

**Goal:** move code, configs and the journal between machines in under two minutes, without carrying client data and without losing the other machine's journal entries.

Three ways, pick the first one that works on the pair of machines:

| Situation | Use |
|---|---|
| Both machines can reach the same git remote | git (best) |
| No git remote, but you can copy one file (Teams, OneDrive, RDP clipboard, share) | `dgh sync` sealed zip (default) |
| A share is mounted on both sides | `scripts/sync.ps1` or `scripts/sync.sh`, then `dgh sync` for the journal |

## A. Sealed zip (default)

On the machine you are leaving:

```
dgh snapshot
dgh sync pack --out C:\work\outbox\dgh-sync-latest.zip
```

`pack` takes git-tracked files when the repo is a git checkout, otherwise everything under the repo, and always leaves out `.venv`, `reports/`, `corpus/`, `runs/`, `samples/raw/`, `*.env`, `*secret*`, `*.pem`, `*.key`, `*.pfx`. It writes `MANIFEST.json` with a SHA-256 per file.

Move the zip. On the machine you are arriving at:

```
dgh sync verify dgh-sync-latest.zip
dgh sync plan   dgh-sync-latest.zip .
dgh sync apply  dgh-sync-latest.zip .
```

- `verify` fails on any changed, missing or extra file. Do not apply a zip that fails.
- `plan` shows `new`, `changed`, `merge`, `unchanged`, and local-only files (which are kept).
- `journal/events.jsonl` and `journal/snapshots.csv` are merged, not overwritten: both machines' entries survive.

## B. git

```
git pull --rebase
python -m unittest discover -s tests -t .
git add -A && git commit -m "T014-T018 cases; Scanline defect" && git push
```

`.gitignore` already excludes raw samples, corpus, reports and secrets. Run `git status` before committing and make sure nothing under `samples/raw/` or `corpus/` is listed.

## C. Mounted share

```
PS>   .\scripts\sync.ps1 -To \\<share>\work\docgenhandler -WhatIf
PS>   .\scripts\sync.ps1 -To \\<share>\work\docgenhandler
WSL$  DRY=1 scripts/sync.sh to /mnt/c/work/docgenhandler
```

These skip journals on purpose (a mirror would overwrite the other side). Carry the journal with method A afterwards.

## First install on a new machine

Online:

```
PS>   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
WSL$  scripts/setup.sh
```

Offline jumpbox (no PyPI): on the laptop run `scripts/wheels.sh ~/dgh-wheels 3.12` (match the jumpbox Python version), copy the folder, then `scripts\setup.ps1 -Wheels C:\dgh-wheels`. Setup ends by running `dgh doctor` and the test suite; both must pass.

Set the mask salt once per user, from the team vault, never in a file:

```
PS>   setx DGH_MASK_SALT "<value>"
WSL$  echo 'export DGH_MASK_SALT="<value>"' >> ~/.bashrc
```

All machines must use the same salt, or the same policy number will mask to different values on each machine.
