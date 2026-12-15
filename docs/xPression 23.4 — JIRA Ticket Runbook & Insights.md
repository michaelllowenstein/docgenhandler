# xPression 23.4 — JIRA Ticket Runbook & Insights

Dec 14, 2026 · @Michael Lowenstein

Of the 177 open CORE tickets, 34 carry the `xpression-upgrade` label or are direct defects/children of this migration — this doc covers those, grouped by what actually has to happen next and whether that work runs through the jumpbox/CloudPC toolkit or somewhere else entirely (vendor, DBA, business sign-off). `CORE-702` and `CORE-740`, both referenced as overdue in `docs/FINDINGS.md`, do not appear anywhere in this export — worth confirming with the PM whether they were closed, renumbered, or simply dropped off this view before assuming they're resolved.

Each ticket gets two things: **Steps**, what to actually run or check, named as jumpbox/CloudPC when that's where it lives; and **Insight**, the non-obvious part — why the step sequence is what it is, or a connection to other tickets/today's findings that isn't visible from the ticket text alone.

## A. Scope and environment foundation

**CORE-544 — Epic: xPression upgrade 23.4.** Tracking only; no jumpbox/CloudPC action of its own. *Insight:* treat it as the roadmap's umbrella — its status should roll up from CORE-593, 708, and 709 rather than being updated directly.

**CORE-593 — Migrate and configure 23.4 DEV templates and related dependencies.** Unassigned; description notes "Larry doing this in the sandbox." *Steps:* jumpbox — run `dgh migrate plan` against `likely_active_docs.csv` to get the actual in-scope count (32 confirmed, 81 `confirm-scope`) versus the unsourced "100 templates" figure. Ask Larry directly what his sandbox migration has actually touched so far, since that's the authoritative answer right now, not anything in Jira. Push the reconciled count back as a comment on this ticket. *Insight:* this card is why the schedule's pace math doesn't close — it isn't really "migrate templates," it's "agree what's in scope," and the real state of that work currently lives outside Jira, in Larry's sandbox.

**CORE-708 — Approve xPression configuration baseline and node parity** (Larry Mangum, In Progress; CFG-013–016). *Steps:* jumpbox — pull current `server.xml` and directory-login/role-mapping config (same snapshot as the Phase 0 jumpbox-snapshot runbook) into outbox, `xpush` to CloudPC, diff against the configuration workbook's CFG-013–016 values. Explicitly do not duplicate CORE-593's template/font work here. *Insight:* this is the ticket that should produce the authoritative `server.xml` — meaning today's `jdom` classpath gap (Policy\_Print\_2) and CORE-780's Spring ASM classpath gap both belong here as findings once confirmed, not as new standalone tickets.

**CORE-709 — Rehearse xPression repository restore and schema upgrade in DEV** (Unassigned, Open; related CORE-588). *Steps:* check first whether this was already rehearsed — the ticket itself says attach existing evidence rather than repeat it. If not done, coordinate a DBA-involved restore rehearsal; this is explicitly outside what the jumpbox toolkit does alone (`xsql` is read-only by design, and the ticket says not to run customer migration/purge scripts). Capture timing and evidence into outbox, `xpush`. *Insight:* the ticket's own warning against re-running this is the first thing to check — ask DBA/middleware before assuming the toolkit needs to do anything here at all.

## B. DEV environment validation, per app

Five tickets, same work statement ("confirm 23.4 starts correctly, connects to required services/data sources, generates output without environment-related errors"), all logged against the same external file, `P:\Projects\2026 xPression Upgrade\Issue Log.xlsx` — not in Jira. All but InDesign are Francesca Carillo, In Progress.

| Ticket | App | Steps |
| --- | --- | --- |
| CORE-721 | xDashboard | jumpbox: `xdash` to open; `xfailed`/`xlogs` to confirm no startup/connectivity errors |
| CORE-723 | xDesign | jumpbox: `xdesign` to open; same log check |
| CORE-725 | xWord | no `xp-tools` shortcut defined — open manually; log check the same way |
| CORE-588 | "Other" | app-specific, not named in the ticket — confirm with Francesca which app this covers before treating it as done |
| CORE-724 | InDesign | no shortcut defined — open manually; log check the same way |

*Insight:* these five are the same checklist run five times, and Policy Print batches are launched through xDashboard — so CORE-730/731/764/770/780 (Section C) are effectively CORE-721's own findings, already in progress. Logging them only in the external Issue Log.xlsx, not against the ticket, risks whoever closes CORE-721 re-discovering problems that are already filed as separate defects. Worth cross-referencing the Issue Log against Section C before marking any of these five done.

## C. Active batch and template defects

**CORE-730 — Policy Print batch failing (nested exception).** Repro: `TRM1801.xml`, `TRM2001.xml`, or `ULA3701.xml`. *Steps:* jumpbox — `xwindow` the run window for each repro file, `xgrab` the masked logs. Compare the full stack trace against today's two Policy\_Print\_2 signatures (`jdom` `NoClassDefFoundError`, `Policy.XML` `FileNotFoundException`). *Insight:* "nested exception... nested Throwable" is a generic Java wrapper — the real cause only shows in the full log, which this ticket doesn't carry. If any of the three repro files produce today's same two errors, this may already be explained rather than a third distinct defect.

**CORE-731 — Policy Print failing, SCANLINE data truncation** (50-char limit, table `CALCULATED_1796143898576`). Repro: `5601WL.xml`. *Steps:* jumpbox — `xsql` (read-only) to inspect the `SCANLINE` column's defined length against what 23.4 is producing. Determine whether the fix is schema (widen the column) or data (truncate/validate upstream) — any DDL change is outside toolkit scope by design. *Insight:* `5601WL` is the exact template from today's Policy\_Print\_2 run (GUID `4045968460`) — but that run never reached a SCANLINE-writing stage before hitting the `Policy.XML` file-not-found error. These are likely two different failure points in the same template, not duplicates; don't assume fixing one resolves the other.

**CORE-764 — SQL truncation, low priority.** Repro: `CL_FOLLOWUP_BATCH_19090.xml` in `Gold Data\Correspondence\Batch`. *Steps:* jumpbox — `xgrab` the Gold Data repro file and its log. *Insight:* same "string exceeds schema length" shape as CORE-731 — worth one schema-width audit across `DEV_REPOSITORY` rather than fixing column by column, ticket by ticket.

**CORE-770 — Policy Print failing, "error in the attached log"** (Unassigned, no detail in this export). *Steps:* the attachment isn't included in a Jira HTML export — open the ticket directly in Jira to read it before doing anything else here. *Insight:* the one ticket in this set genuinely blocked on Jira access rather than the jumpbox — don't guess at its content from the other defects.

**CORE-780 — Annuity batches failing**, `NoClassDefFoundError: org.springframework.asm.ClassVisitor` (Larry Mangum). *Steps:* jumpbox — same pattern as today's `jdom` investigation: `Get-ChildItem -Filter "spring-asm*.jar" -Recurse`, then `Select-String` on `server.xml` for library/fileset refs to it. *Insight:* this is the same class of defect as today's `jdom` finding — a missing classpath entry on the 23.4 Liberty server, not an annuity-specific bug. Worth fixing `server.xml` comprehensively once (feed into CORE-708) rather than jar-by-jar as each batch type turns up missing one.

**CORE-787 — Unable to update the `.dotm` template** (Francesca Carillo, likely permissions; "working with Larry"). *Steps:* jumpbox — `icacls` on the template folder to check ACLs (standard PowerShell, not an `xp-tools` function). Confirm with Larry whether it's a local jumpbox permission or a shared-drive (`D:\Shared\xPression\...`) permission. *Insight:* already self-diagnosed as "probably permissions" in the ticket — the useful contribution here is confirming which layer, not re-investigating from scratch.

## D. TEST and production gates

**CORE-706 — Confirm vendor-supported TEST/production runtime.** DEV runs Open Liberty 25.0.0.12 / IBM Semeru 21; OpenText hasn't certified that Liberty release. Tied to CORE-702 (missing from this export). *Steps:* jumpbox — capture the exact installed versions (`java -version`, Liberty server info) as evidence to send OpenText. *Insight:* a vendor-relationship gate, not a technical one — the jumpbox's only job is an accurate version fingerprint; the rest depends on a vendor answer this toolkit can't produce.

**CORE-707 — Prove unattended Policy Print/CorrBatchJob scheduling (Quartz).** Tied to CORE-702 and OpenText case CS0720813. *Steps:* once CORE-706 settles the runtime, trigger a real scheduler-initiated run (not manual via xDashboard) and capture it with `xwindow`/`xgrab`. *Insight:* the ticket explicitly says dashboard runs "do not prove the Quartz path" — everything triggered by hand through xDashboard this week, including today's Policy\_Print\_2 investigation, does not count as evidence for this ticket.

**CORE-710 — Reconcile post-batch scripts and validate downstream receipt.**\
*Steps:* jumpbox — compare `Post_Batch.bat` against the candidate `Post_Batch2` logic; `xgrab` logs from a representative run, push for downstream confirmation.\
*Insight:* the ticket explicitly flags `Post_Batch2` as unapproved — don't assume the newer script is the one to validate against.

**CORE-711 — Match 4.6 SP1 vs 23.4 correspondence output** (125 before/after PDFs; Arslan Kabulniyazov). *Steps:* jumpbox — `xdocs`/`xmanifest` to produce content-free manifests of the before/after PDF sets for QA's crosswalk; check overlap with `dgh compare`/`dgh pf verify` before building anything new. *Insight:* the ticket explicitly says not to reopen the dropped combined correspondence/1099 card — scope discipline matters more than technical effort here.

**CORE-713 — Validate authoring clients and workstation compatibility** (xDesign, xPresso for Word/InDesign; Francesca Carillo). *Steps:* desktop validation, not jumpbox/CloudPC directly; coordinate timing with CORE-771's desktop rollout. *Insight:* explicitly excludes eCor Edge/Chrome and the IBM i bridge (those are CORE-542/570) — keep this narrowly about Word/InDesign/xDesign client installs.

**CORE-714 — Prove TEST performance, close TEST exit.**\
*Steps:* jumpbox/CloudPC — this is exactly what `dgh timings jobs`/`dgh timings compare` is for (already an open item from today): representative batch volumes, elapsed time, error rate, resource observations against agreed thresholds.\
*Insight:* closing CORE-714 and finishing today's DEV-slowness thread are the same piece of work, not two separate ones.

**CORE-715 — Run 4-day UAT, record go/no-go.**\
*Steps:* scheduling/business task; confirm TEST sign-off evidence (CORE-714) is attached before scheduling dates, per the ticket's own warning against copying stale tracker dates.

**CORE-716 — Monitor production cycles, hand over to Operations.**\
*Steps:* confirm Operations is pointed at the current `runbooks/` in the `docgenhandler` repo, not whatever existed pre-migration, before handoff.

**CORE-717 — Prepare and execute production cutover and rollback plan.**\
*Steps:* stage a rollback rehearsal in TEST using the same jumpbox→CloudPC evidence pattern built this week.\
*Insight:* everything built this week — `xp-tools`, `dgh`, the transfer runbook — exists to make this one ticket survivable. Treat CORE-717 as the reason the toolkit was built, not just one more item on the list.

## E. Output validation stories

Same pattern across all seven: generate in 23.4, compare to the 4.6 SP1 baseline, log via `xdocs`/`xmanifest`.

| Ticket | What | Note |
| --- | --- | --- |
| CORE-591 | FMV output | Suzanne Mecham |
| CORE-592 | Policy print output | Author's own note: "large, suggest it be broken down into smaller chunks" — actionable as-is: split by document type before starting, don't validate as one story |
| CORE-594 | Annual statement output | — |
| CORE-595 | Optional paragraphs (interactive letters) | Francesca Carillo, In Progress — validated in the test environment, not jumpbox |
| CORE-669 | Sureify application output | Francesca Carillo |
| CORE-670 | Vendor print — LOB | Send PostScript samples of correspondence + policy print (MLTA, GIWL); not a jumpbox-side close, vendor has to confirm |
| CORE-671 | Vendor print — XBP (Exela) | Send samples + do envelope testing for the mailing-address window |

*Insight:* CORE-670/671 are the two in this group that can't be closed from the jumpbox at all — producing the samples is the toolkit's part, but the ticket stays open until the vendor confirms printability, which is outside this team's control and worth flagging as a schedule risk now rather than when the Dec 31 date gets close.

## F. Tooling and automation

**CORE-680 — Port the xPression letter-comparison script from Python to TypeScript** (Arslan Kabulniyazov). `docs/FINDINGS.md` already flags this as overlapping `dgh compare`/`dgh pf verify`. *Steps:* before porting anything, decide whether the port is still needed now that `dgh` exists — compare what the Python script's comparison logic does (text, word positions, layout checks) against what `dgh compare`/`dgh pf verify` already cover. *Insight:* this is a decide-then-maybe-build ticket, not a build ticket — porting first and discovering the overlap after is the expensive order.

**CORE-745 — xPression Test Customization Scripts** (Oscar Coronado, In Progress). *Steps:* the ticket's Work/Done-when/Sources fields are all empty in this export — get Oscar to fill those in before treating this as actionable; there's nothing here to act on yet.

**CORE-532 — Automation: batch letter regression** (FAST → Life+ cycle → Content Navigator; Arslan Kabulniyazov). Starts with Free Look (10497B) and Beneficiary change (`Auto_SV_BEN_CHG_20542`), triggered via FAST E2E. *Steps:* test-automation work, not jumpbox-centric — the two named scenarios are the concrete starting point.

## G. Infrastructure

**CORE-771 — Desktop users: change/add URL on desktop** (Christina Burchett). Vince needs about a week's lead time to build the update script; target machine reference is `VM-TSC-09` (no IBM i Access client). *Steps:* notify Vince now if not already done, given the lead time; coordinate the script's release with the xPression rollout date so desktop shortcuts update at the same moment production cuts over; create the CMR deployment task once a date is set; warn users in advance that the shortcut may be briefly unavailable during the update. *Insight:* this ticket's timeline is driven entirely by CORE-717's cutover date — the one-week lead time means Vince needs the cutover date confirmed about a week before CORE-717 executes, not on the day.
