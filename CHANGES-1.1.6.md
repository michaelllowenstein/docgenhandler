# docgenhandler 1.1.6 (15 December 2026)

1.1.6 = **1.1.5** (Jira-runbook thread: CORE-670 PostScript verify, CORE-671 PDF regions, CORE-707/710 logscan signatures,
CORE-714 TIMINGS mapping, short-`dgh` fix) **plus** the jumpbox work of 14 December that 1.1.5 did not carry.
Use 1.1.6, not 1.1.5: the 1.1.5 zip has no `scripts/xp-tools.ps1`.

| Added on top of 1.1.5 | What it is |
|---|---|
| `scripts/xp-tools.ps1` | jumpbox toolkit: `xpull`/`xpush` without robocopy (ERROR 31 fix), app shortcuts, `xlogs`/`xfailed`/`xwindow` (masked logs), `xdocs`/`xmanifest` (document facts, no content), read-only `xsql`, `xsnapshot` (environment report) |
| `scripts/profiles/cloudpc-PROFILE.ps1`, `scripts/profiles/jumpbox.rdp` | CloudPC profile (`drop`, `inbox`, `outbox`, `jb`) and the optimised RDP file |
| `scripts/profiles/jumpbox-PROFILE.ps1` | 1.1.5's version kept (it loads dgh-profile, jumpbox-profile and xp-tools, and checks `dgh`) |
| `runbooks/JUMPBOX-QUICKREF.md`, `runbooks/XRESPONSE-LOGIN.md`, `runbooks/SESSION-2026-12-14.md` | quick reference, xResponse login defect record, day summary |
| `runbooks/SETUP-CLOUDPC-JUMPBOX.md`, `runbooks/JUMPBOX-WORKSPACE.md` | no robocopy reading from `\\tsclient`; WSL link rule |
| `runbooks/UPDATE.md` | version references updated to 1.1.6 |

Tests: 145 run, OK (1 skipped: Ghostscript/Poppler not installed here). PowerShell scripts parse in PowerShell 7.4; not run on Windows PowerShell 5.1, the jumpbox or the CloudPC.
