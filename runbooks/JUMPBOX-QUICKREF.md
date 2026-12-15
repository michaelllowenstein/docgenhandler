# Jumpbox quick reference (CloudPC ↔ jumpbox, xPression DEV)

One page of the commands worked out on 2026-12-14. `JB-PS>` = PowerShell on the jumpbox (`prdxprjmp04`), `CPC-PS>` = PowerShell on the CloudPC, `WSL$` = WSL on the CloudPC.
Everything here only reads from servers, shares and the database. The only writes are to `C:\work\outbox` / `C:\work\inbox` and your own profiles.

## 1. Layout and the one rule

```
CloudPC                                       Jumpbox
C:\work\outbox  (WSL ~/outbox)  ── xpull ──>  C:\work\inbox
C:\work\inbox   (WSL ~/inbox)   <── xpush ──  C:\work\outbox
C:\work\jumpbox.rdp                           C:\work\scripts\xp-tools.ps1, jumpbox-profile.ps1
```
- **The jumpbox does every transfer**, through the RDP drive `\\tsclient\C`. The CloudPC has no `xpull`/`xpush`.
- On the CloudPC, `C:\work\inbox` and `C:\work\outbox` must be **real folders**. WSL links live in `~` only:
  `WSL$ ln -sfn /mnt/c/work/inbox ~/inbox; ln -sfn /mnt/c/work/outbox ~/outbox; ls -ld ~/inbox ~/outbox` (both show `->`).

## 2. Profiles

| Machine | File in this package | Install |
|---|---|---|
| Jumpbox | `scripts/profiles/jumpbox-PROFILE.ps1` | `JB-PS> New-Item -ItemType File -Force $PROFILE; notepad $PROFILE`, paste, save, open a new window |
| CloudPC | `scripts/profiles/cloudpc-PROFILE.ps1` (`drop`, `inbox`, `outbox`, `jb`) | same, on the CloudPC |
| CloudPC | `scripts/profiles/jumpbox.rdp` (optimised RDP file) | save as `C:\work\jumpbox.rdp`, connect with `mstsc C:\work\jumpbox.rdp` |

If profiles won't load ("running scripts is disabled"): `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` (per user, no admin).

Install xp-tools on the jumpbox (no working `xpull` needed):
```
CPC:    put xp-tools.ps1 in C:\work\outbox
JB-PS>  New-Item -ItemType Directory -Force C:\work\scripts | Out-Null
JB-PS>  Copy-Item \\tsclient\C\work\outbox\xp-tools.ps1 C:\work\scripts\ -Force
JB-PS>  (new window) xhelp ; (Get-Command xpull).Definition     # must mention _xsync
```
`jumpbox-profile.ps1` must be named with the hyphen in `C:\work\scripts`.

## 3. xp-tools commands (jumpbox)

| Command | Does |
|---|---|
| `xpull` / `xpush` / `xbox` | mailbox: CloudPC outbox → jumpbox inbox / jumpbox outbox → CloudPC inbox / newest files in both |
| `xadmin` `xdash` `xresponse` `xdesign` `xrevise` `xapps` | open the DEV app pages (`xDesign` path unconfirmed) |
| `xlogroot` | find the UNC path to the server's `D:\Shared\xPression\xPressionLogs\JobLogs` |
| `xlogs` / `xfailed` `[-Since -Until -Root -Recurse]` | job logs in a window / those with error, exception, fail, severe, fatal |
| `xshow <log>` / `xtail <log>` | grep -n -C2 / tail -f |
| `xwindow '<start>' '<end>' -Label <name> [-All]` | failing logs in a job's window → masked → CloudPC |
| `xdocs [-Since -Until -Filter]` | rendered documents on the Output share (set `$XP.Output` first) |
| `xdocs … \| xmanifest -Label <name>` | time, size, PDF pages, SHA-256, **no content** → CloudPC |
| `xdocs … \| xgrab -NoMask -Label <name>` | the documents themselves: synthetic or client-approved data only |
| `xsnapshot [-NoPush] [-NoSql] [-ExtraHosts host:port]` | read-only environment report → `outbox\snapshot-<stamp>\snapshot.txt` → CloudPC (machine, tools, xPression AD groups, `C:\work`, RDP drive, ports, app HTTP status, log shares, newest/failing job log names, SQL version and databases). Masked; check before it leaves |
| `xsql "<SELECT…>" [-Database <db>]` | read-only query as your Windows login (default server `devsql28,1433`) |

Failed job, end to end:
```
JB-PS>  xfailed -Since '2026-12-14 11:26' -Until '2026-12-14 11:31' | ft LastWriteTime, Name, Hits, First -Auto
JB-PS>  xwindow '2026-12-14 11:28' '2026-12-14 11:29' -Label policy-print-2
JB-PS>  xdocs -Since '2026-12-14 11:26' -Until '2026-12-14 11:31' | xmanifest -Label policy-print-2-docs
JB-PS>  xwindow '2026-12-13 12:45' '2026-12-13 13:03' -All -Label policy-print-ok      # passing control
WSL$    grep -n -i -E 'error|exception|fail' ~/inbox/policy-print-2-*/* ; column -s, -t < ~/inbox/policy-print-2-docs-*.csv
```
Masking covers SSN shapes, 9–10-digit numbers and e-mail addresses. Check file names in manifests: they can contain policy numbers.

## 4. Mailbox troubleshooting (all seen on 2026-12-14)

| Symptom | Cause | Fix |
|---|---|---|
| `xpush` shows `*EXTRA File`, Copied 0 | an old `xpush` with source and destination swapped (`robocopy <from> <to>`) | replace `$PROFILE` with `jumpbox-PROFILE.ps1`; new window |
| robocopy summary block appears | an old definition is loaded, not xp-tools | `(Get-Command xpull).Definition`; new window |
| `ERROR 31 … Scanning Source Directory \\tsclient\…` | robocopy can't read from `\\tsclient` on this jumpbox; `Get-ChildItem` can | use xp-tools `xpull` (plain PowerShell) or `Copy-Item` |
| jumpbox sees an empty outbox | WSL wrote into a real `~/outbox` folder on the Linux disk | `ls -ld ~/outbox`; move files to `/mnt/c/work/outbox`, then `ln -sfn` |
| `\\tsclient` missing | session not started from the saved `.rdp`, or policy | reconnect with `jumpbox.rdp`; `Test-Path \\tsclient\C\work` |
| `Add-Content $PROFILE` "Could not find a part of the path" | profile folder doesn't exist yet | `New-Item -ItemType File -Force $PROFILE` |
| `D:` not found on the jumpbox | `D:` is the server's drive | use the UNC path (`xlogroot`) |

Text without files: clipboard (`Set-Clipboard` / `powershell.exe Get-Clipboard` in WSL) if `redirectclipboard:i:1` and policy allow it; otherwise write a file to `\\tsclient\C\work\inbox\msg.txt`.

## 5. AD groups (no RSAT on the jumpbox)

```
JB-PS> [Security.Principal.WindowsIdentity]::GetCurrent().Groups | % { try { $_.Translate([Security.Principal.NTAccount]).Value } catch { $_.Value } } | sort   # all, incl. nested
JB-PS> ([adsisearcher]"(samaccountname=$env:USERNAME)").FindOne().Properties.memberof | % { ($_ -split ',')[0] -replace '^CN=' } | sort   # direct
JB-PS> whoami /groups /fo csv | ConvertFrom-Csv | select -Expand 'Group Name' | sort
JB-PS> ([adsisearcher]"(&(objectCategory=group)(cn=*xResponse*))").FindAll() | % { $_.Properties.cn; $_.Properties.managedby }   # find a group + owner
JB-PS> net group "<group>" /domain                                                                                                # members
JB-PS> function adgroups($u){ ([adsisearcher]"(samaccountname=$u)").FindOne().Properties.memberof | % { ($_ -split ',')[0] -replace '^CN=' } | sort }
JB-PS> Compare-Object (adgroups GOODUSER) (adgroups BADUSER)                                                                       # <= only the working user
```
Changing membership is a change to shared AD: request it from the group owner (`managedby`). Only with delegated rights: `net group "<group>" <user> /add /domain`. New groups appear after signing out and back in.

## 6. Database (DEV repository)

```
JB-PS> Test-NetConnection devsql28 -Port 1433 | select TcpTestSucceeded
JB-PS> xsql "SELECT name FROM sys.databases ORDER BY name" | ft
JB-PS> xsql "SELECT DATABASEPROPERTYEX(DB_NAME(),'Collation') AS c" -Database <xpressionDb>
```
Your own Windows login only; never the application's service account or a password from a config file. `Login failed (18456)` → ask the DBA for read-only (`db_datareader`) on the DEV xPression database. `devsql28` comes from the engagement reference; confirm it against the app's `<dataSource>`.

## 7. SSH (check only)

```
CPC-PS> Get-Service sshd -ErrorAction SilentlyContinue; Get-NetTCPConnection -LocalPort 22 -State Listen -ErrorAction SilentlyContinue
JB-PS>  Test-NetConnection <cloudpc-hostname> -Port 22 | select TcpTestSucceeded
```
Enabling OpenSSH Server or opening port 22 on a managed Cloud PC is an IT/security change; request it. For files, `xpull`/`xpush` already do what `scp` would.
