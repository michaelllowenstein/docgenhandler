# Updating docgenhandler on a machine that already has it

15 December 2026 · docgenhandler 1.1.6

Use this when a new release zip or bundle arrives and the folder already exists (laptop WSL, jumpbox, CloudPC). For a first install, use `BUILD-FROM-SCRATCH.md`.

## What an update must preserve

| Keep | Why |
|---|---|
| `engagements/<name>/` config you edited (workspace.toml, preflight.toml, mapping, tracker) | your engagement state; a release must never overwrite it |
| `engagements/<name>/journal/`, `reports/`, `samples/raw/` | evidence and client data; never in a release, never touched |
| `.venv/` | reused; setup refreshes it |

Everything else (package, tests, scripts, runbooks, Makefile, justfile) is replaced as a unit. A half-replaced set is what produced `invalid choice: 'flow'`.

## A. Folder from the zip, or a git repo of your own (in place)

Extract the update script alone first, then run it against the zip:

```
WSL$  cd ~/work/docgenhandler
WSL$  unzip -o -j /mnt/c/work/docgenhandler-1.1.6.zip docgenhandler/scripts/update-in-place.sh -d scripts/
WSL$  bash scripts/update-in-place.sh /mnt/c/work/docgenhandler-1.1.6.zip
```

The script:

1. backs up every file it replaces to `.dgh-backup/<stamp>.tgz`;
2. replaces the code;
3. keeps engagement files that already exist and lists the ones that differ from the shipped defaults;
4. restores exec bits;
5. runs `dgh doctor` and the test suite.

**Expect** these lines:

- `docgenhandler 1.1.6: N file(s) updated, M added`
- `release    tree matches release 1.1.6`
- `Ran 145 tests ... OK (skipped=1 without Ghostscript)`

The exit code is 0.

**If it differs:**

- `kept your version of ... engagement file(s)`: this is information, not an error. Review each listed file with `diff <(unzip -p <zip> docgenhandler/<file>) <file>`. Copy over the default only if your edit was not deliberate. Without `[[mask]]` rules, masking leaves names and policy numbers in clear text.
- `launchers not executable`: the script already fixed this. Rerun `dgh doctor`.
- A test fails: send the output. Your previous code is in `.dgh-backup/<stamp>.tgz`. Roll back with `tar -xzf .dgh-backup/<stamp>.tgz`.

**If the folder is your own git repo,** commit the update so your history matches the files: `git add -A && git commit -m "docgenhandler 1.1.6"`.

## B. Folder cloned from the release bundle

```
WSL$  cd ~/work/docgenhandler
WSL$  git status --short            # commit or stash your engagement edits first
WSL$  git pull /mnt/c/work/docgenhandler-1.1.6.bundle main
WSL$  scripts/setup.sh
```

`git pull` says "refusing to merge unrelated histories" when the folder is not a clone of the bundle. Use A instead.

## C. Windows (jumpbox, CloudPC)

```
PS>   Expand-Archive -Force C:\work\docgenhandler-1.1.6.zip C:\work\_new
PS>   robocopy C:\work\_new\docgenhandler C:\work\docgenhandler /E /XD engagements
PS>   robocopy C:\work\_new\docgenhandler\engagements C:\work\docgenhandler\engagements /E /XC /XN /XO
PS>   cd C:\work\docgenhandler; .\scripts\setup.ps1
```

The second robocopy adds only engagement files you do not have. `/XC /XN /XO` skips every file that already exists.

## Afterwards

- `make guide` or `just guide` shows the developer guide.
- `dgh doctor` (or `make doctor-tree`) shows whether the folder still matches the release, at any time.
- Record it: `dgh log --kind decision "dgh 1.1.6 installed on <machine>"`.
