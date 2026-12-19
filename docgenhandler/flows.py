"""Named workflows: the daily reps and the stage procedures as one-word commands.

`dgh flow NAME KEY=VALUE ...` runs a fixed sequence of dgh commands, printing what each
step is for, and exits with the worst step result (0 pass, 1 findings, 2 error). The
Makefile and justfile at the repo root are thin wrappers over these flows, so the logic
(dates, paths, Windows vs WSL) lives in one place and both tools behave the same.

  dgh flow list                 one line per flow
  dgh flow guide [NAME|--all]   the developer guide: responsibility, parameters, every step
  dgh flow NAME --dry-run ...   show the commands without running them

Steps marked "manual" are things only a person can do in xPression (render in xResponse,
check in from Designer). The flow prints them as a checkpoint and carries on.
"""
from __future__ import annotations

import datetime as dt
import io
import os
import shlex
import sys
import textwrap
from contextlib import redirect_stdout
from dataclasses import dataclass, field
from pathlib import Path

from . import workspace


@dataclass
class Param:
    name: str
    help: str
    default: str | None = None        # None = required; "" = optional
    example: str = ""


@dataclass
class Step:
    argv: list[str] | None            # dgh arguments with {VAR} placeholders; None for a manual step
    why: str
    when: str = ""                    # run only if this variable is non-empty
    manual: str = ""                  # text for a manual checkpoint
    windows_only: bool = False


@dataclass
class Flow:
    name: str
    group: str
    summary: str
    responsibility: str
    steps: list[Step]
    params: list[Param] = field(default_factory=list)
    runbook: str = ""


GROUPS = [
    ("daily", "Daily rhythm"),
    ("case", "Recording cases"),
    ("framework", "xPression framework and environment"),
    ("xdesign", "xDesign template work"),
    ("xresponse", "xResponse preparation"),
    ("batch", "Batch document processing checkpoints"),
    ("samples", "Generating good sample files"),
    ("stage", "Stage procedures S1 to S8"),
    ("gate", "Environment audit, gates and practice"),
    ("meta", "Toolkit housekeeping"),
]

S = Step
P = Param

FLOWS: list[Flow] = [
    # ------------------------------------------------------------------ daily
    Flow("open-day", "daily", "start the day: sync in, check workspace, dashboard, Jira, today's queue",
         "Brings this machine level with the one you used last, proves the workspace resolves, "
         "records today's snapshot and shows the dashboard, then lists Jira gates, overdue and "
         "unassigned items and regenerates the migration plan so today's planned_date rows are "
         "your queue. Run it first thing on every machine you will use that day.",
         [S(["sync", "verify", "{ZIP}"], "refuse a damaged or tampered sync bundle before applying it", when="ZIP"),
          S(["sync", "apply", "{ZIP}", "{REPO}"], "merge the other machine's code, configs and journal", when="ZIP"),
          S(["ws", "show"], "every workspace path should say ok (baseline/candidate only on the jumpbox)"),
          S(["today"], "snapshot + dashboard + stand-up draft; read what did not move yesterday"),
          S(["jira", "summary"], "gates in order, overdue, unassigned, defect clusters"),
          S(["migrate", "plan"], "reports/migration/migration_path.csv: filter planned_date = today")],
         [P("ZIP", "sync bundle from the other machine", "", "C:\\work\\inbox\\dgh-sync-latest.zip")],
         "runbooks/daily/01-morning-start.md"),
    Flow("close-day", "daily", "end the day: open cases, matrix check, snapshot, stand-up file, sync out",
         "Shows cases still PENDING (anything you ran today should not be), checks the matrix rules "
         "(PASS needs baseline and evidence, FAIL needs a defect), records the snapshot, writes "
         "reports/standup-YYYYMMDD.md and packs a sealed sync bundle for the next machine.",
         [S(["matrix", "list", "--status", "PENDING"], "nothing you executed today should still be PENDING"),
          S(["matrix", "check"], "must print 0 problem(s) before you hand off"),
          S(["today", "--save"], "snapshot (idempotent) + dashboard + stand-up written to reports/"),
          S(["sync", "pack", "--out", "{ZIP}"], "sealed bundle with SHA-256 manifest; journals merge on apply")],
         [P("ZIP", "where to write the sync bundle", "{HOME}/dgh-sync-latest.zip")],
         "runbooks/daily/07-end-of-day.md"),
    Flow("dash", "daily", "terminal dashboard only",
         "KPIs against the 31 December target, coverage bar, burn-up, client defects by root cause, "
         "Jira buckets and clusters, gates, today's journal and suggested next actions.",
         [S(["dash"], "for old consoles run dgh dash --ascii --no-color")]),
    Flow("standup", "daily", "stand-up markdown from the journal and snapshots, saved to reports/",
         "Progress since the last snapshot, what was fixed, defects found, runs, decisions, notes and "
         "blockers (with Jira keys). Repeated runs are grouped with a count.",
         [S(["standup", "--save"], "paste into Teams or the stand-up doc")], [], "runbooks/daily/07-end-of-day.md"),
    Flow("sync-out", "daily", "pack a sealed sync bundle for another machine",
         "Takes git-tracked files (or everything when not a git checkout), never .venv, reports, corpus, "
         "runs, samples/raw or secrets, and seals them with a SHA-256 manifest.",
         [S(["snapshot"], "so the other machine sees today's numbers"),
          S(["sync", "pack", "--out", "{ZIP}"], "move this one file by any channel")],
         [P("ZIP", "where to write the bundle", "{HOME}/dgh-sync-latest.zip")], "runbooks/daily/04-sync-machines.md"),
    Flow("sync-in", "daily", "verify, preview and apply a sync bundle from another machine",
         "Stops if any file in the bundle changed in transit. The plan shows new, changed and merged "
         "files before anything is written; journals are merged, local-only files are kept.",
         [S(["sync", "verify", "{ZIP}"], "any hash mismatch stops the flow"),
          S(["sync", "plan", "{ZIP}", "{REPO}"], "what will change"),
          S(["sync", "apply", "{ZIP}", "{REPO}"], "write it")],
         [P("ZIP", "the bundle to apply", "{HOME}/dgh-sync-latest.zip")], "runbooks/daily/04-sync-machines.md"),
    Flow("note", "daily", "add a journal line (kind: note, run, fix, defect, blocker, decision, meeting, access)",
         "Everything logged appears in the stand-up under its kind, with Jira references.",
         [S(["log", "--kind", "{KIND}", "{TEXT}"], "plain journal line", when="TEXT")],
         [P("TEXT", "what happened", None, "waiting on DBA for restore window"),
          P("KIND", "note | run | fix | defect | blocker | decision | meeting | access", "note")]),
    Flow("watch", "daily", "continuous defect detection: scan new logs, intake, job history and the document list",
         "Reads every source in watch.toml (copies or read-only mounts), clusters findings by root cause, "
         "and reports only what is new, back or growing since the last run. Writes the digest to "
         "watch/digests/latest.md for the team; exit 1 when a new or returning cluster is an error. "
         "Schedule it (Task Scheduler / cron) or pass INTERVAL to repeat. Never touches a server or share.",
         [S(["watch", "run", "--interval", "{INTERVAL}"], "new, back and growing clusters; digest path printed",
            when="INTERVAL"),
          S(["watch", "run"], "one pass; exit 1 on a new error cluster", when="!INTERVAL"),
          S(["watch", "status"], "what is still open (acked and resolved hidden)")],
         [P("INTERVAL", "minutes between passes (empty = once)", "", "30")], "runbooks/WATCH.md"),
    Flow("watch-ticket", "daily", "ticket-ready defect record for one watch cluster",
         "Facts from the ledger (counts, redacted subjects, templates, evidence lines, first layer, next check); "
         "everything not yet known is marked confirm. Paste into Jira after reproducing; nothing is filed for you.",
         [S(["watch", "ticket", "{FP}"], "copy into the defect log or Jira")],
         [P("FP", "cluster fingerprint from the digest or dgh watch status", None, "5fc4b034c0")], "runbooks/WATCH.md"),
    # ------------------------------------------------------------------ cases
    Flow("case", "case", "add a validation matrix row (one template version x fixture x workflow x scenario)",
         "Creates the row before anything runs, status PENDING, and prints its case ID. Without a "
         "baseline the case will have to be recorded BLOCKED, not eyeballed.",
         [S(["matrix", "add", "--template", "{TEMPLATE}", "--workflow", "{WORKFLOW}", "--scenario", "{SCENARIO}",
             "--environment", "{ENV}", "--template-version", "{VERSION}", "--fixture-id", "{FIXTURE}",
             "--baseline-reference", "{BASELINE_REF}", "--owner", "{OWNER}"], "new PENDING row; note the case ID")],
         [P("TEMPLATE", "template ID", None, "T014"), P("WORKFLOW", "batch | interactive | designer | other", None, "batch"),
          P("SCENARIO", "what this case exercises", None, "term policy, 3 riders, NY"),
          P("ENV", "DEV or TEST", "DEV"), P("VERSION", "template version", ""), P("FIXTURE", "fixture ID", ""),
          P("BASELINE_REF", "baseline path or approval", ""), P("OWNER", "who runs it", "")],
         "runbooks/daily/02-validate-template-case.md"),
    Flow("pass", "case", "record a PASS (needs baseline and evidence)",
         "Sets the case to PASS with the baseline reference, the evidence report path and the job or "
         "request ID, timestamps it in your timezone and logs it as a fix.",
         [S(["matrix", "set", "{CASE}", "pass", "--baseline", "{BASELINE}", "--evidence", "{EVIDENCE}", "--job", "{JOB}"],
            "the matrix refuses a PASS without baseline and evidence")],
         [P("CASE", "case ID", None, "C0007"), P("BASELINE", "baseline reference", None, "corpus/baseline/T014"),
          P("EVIDENCE", "report path", None, "reports/T014-compare"), P("JOB", "job or request ID", "")]),
    Flow("fail", "case", "record a FAIL (needs a defect ID and evidence)",
         "Sets the case to FAIL linked to the defect, with what you observed and the evidence path.",
         [S(["matrix", "set", "{CASE}", "fail", "--defect", "{DEFECT}", "--evidence", "{EVIDENCE}", "--actual", "{ACTUAL}"],
            "one defect per shared cause; reuse an existing cluster key")],
         [P("CASE", "case ID", None, "C0007"), P("DEFECT", "defect or Jira key", None, "CORE-731"),
          P("EVIDENCE", "report path", None, "reports/T014-verify"), P("ACTUAL", "what you saw", None, "Scanline cut at 50")],
         "runbooks/daily/03-log-defect.md"),
    Flow("blocked", "case", "record a BLOCKED case with the missing prerequisite",
         "Use when the case cannot run: no baseline, no access, job owner unavailable. Name the gap.",
         [S(["matrix", "set", "{CASE}", "blocked", "--actual", "{ACTUAL}"], "blocked is a result, not a failure")],
         [P("CASE", "case ID", None, "C0007"), P("ACTUAL", "what is missing and who owns it", None, "no 4.6 output; asked Larry")]),
    Flow("pending", "case", "list PENDING cases and check matrix consistency",
         "Quick view of what is still open and whether any row breaks the matrix rules.",
         [S(["matrix", "list", "--status", "PENDING"], "open cases"),
          S(["matrix", "check"], "0 problem(s) expected"),
          S(["matrix", "coverage"], "templates PASS / FAIL / BLOCKED / PENDING against the target")]),
    # ------------------------------------------------------------------ framework
    Flow("env-check", "framework", "is DEV reachable: ports from the jumpbox, plus the core audit checks",
         "On Windows runs env-reach (Test-NetConnection to the app on 9443, both VIPs, SQL and PFISH). "
         "Everywhere, runs the read-only audit checks tagged CORE-588 into a timestamped folder. "
         "Closed ports mean network or VPN, not templates.",
         [S(["tools", "run", "env-reach"], "TCP reachability of the DEV hosts", windows_only=True),
          S(["audit", "run", "{AUDIT}", "--only", "CORE-588", "--out", "{REPORTS}/audit/quick-{STAMP}"],
            "DNS, TCP, HTTPS for the DEV gate; report.html in the folder")],
         [], "runbooks/stages/E1-environment-audit.md"),
    Flow("logs", "framework", "scan a log folder for known xPression and Liberty error signatures",
         "Counts Quartz 6017, CWNEN1000E, JobBatchRunSL, TRM1801/TRM2001, ULA3701 and SQL truncation "
         "(plus severity) with first and last timestamps. Line the first one up with the job ID.",
         [S(["ops", "logscan", "{DIR}", "--since", "{SINCE}"], "exit 1 when batch-breaking signatures are present", when="SINCE"),
          S(["ops", "logscan", "{DIR}"], "whole folder", when="!SINCE")],
         [P("DIR", "log folder (copied locally or mounted)", None, "reports/logs/2026-12-14"),
          P("SINCE", "ISO time to start from", "", "2026-12-14T10:00")],
         "runbooks/daily/05-batch-intake-and-logs.md"),
    Flow("doctor", "framework", "toolkit and environment fingerprint",
         "Python and lxml (required), Poppler, pypdf, Java, fonts. Compare between machines when "
         "they disagree on a page count or font.",
         [S(["doctor"], "lxml is the only hard requirement"), S(["ws", "show"], "workspace paths")]),
    # ------------------------------------------------------------------ xdesign
    Flow("design-pre", "xdesign", "before opening a template in Designer: matrix row, input check, mapping check",
         "Adds a designer row, pre-flights the input the template will bind to, and runs the mapping "
         "spec over it. A required source missing here is a defect found without opening Designer.",
         [S(["matrix", "add", "--template", "{TEMPLATE}", "--workflow", "designer", "--environment", "DEV",
             "--template-version", "{VERSION}", "--scenario", "migrate/compile"], "the Designer step is a case too"),
          S(["pf", "validate", "{FILE}"], "input clean, or its finding already known"),
          S(["map", "apply", "{MAPPING}", "{FILE}", "--out", "{REPORTS}/{TEMPLATE}-mapped-{STAMP}.xml"],
            "every issue the mapping finds for this input")],
         [P("TEMPLATE", "template ID", None, "T014"), P("FILE", "input XML the template binds", None, "corpus/candidate-inputs/T014.xml"),
          P("VERSION", "version you are about to create", "")], "runbooks/stages/S3-migrate-and-map.md"),
    Flow("design-checkin", "xdesign", "after a Designer check-in: log it, then the manual render checkpoint",
         "A check-in changes DEV for everyone, so the log line names environment, object, expected "
         "effect and how you will verify it. The next step (render) is yours in xResponse or batch.",
         [S(["log", "--kind", "run", "{TEMPLATE} v{VERSION} checked in to DEV Designer profile; expected: {EFFECT}"],
            "shared-environment change record"),
          S(None, "render next", manual="Render the template in xResponse (just xresponse-prep) or batch (just cp0), "
                                       "save output to corpus/candidate/{TEMPLATE}/, then run: just stage-compare")],
         [P("TEMPLATE", "template ID", None, "T014"), P("VERSION", "new version", None, "3"),
          P("EFFECT", "what should change", None, "Scanline field widened")], "runbooks/stages/S3-migrate-and-map.md"),
    Flow("map-check", "xdesign", "prove the mapping spec: apply to the sample, diff, coverage over the corpus",
         "Applies the mapping to the masked sample and diffs the result (the identity scaffold gives "
         "zero differences, so any difference is your edit), then reports missing sources and unmapped "
         "leaves across the synthetic corpus.",
         [S(["map", "apply", "{MAPPING}", "{SAMPLE}", "--out", "{REPORTS}/mapped-{STAMP}.xml"], "issues per field"),
          S(["pf", "diff", "{SAMPLE}", "{REPORTS}/mapped-{STAMP}.xml"], "what the mapping changes"),
          S(["map", "coverage", "{MAPPING}", "{CORPUS}"], "missing sources and unmapped leaves", when="CORPUS")],
         [P("SAMPLE", "masked sample", "{DEFAULT_SAMPLE}"), P("CORPUS", "folder of XML to check coverage over", "")],
         "runbooks/stages/S3-migrate-and-map.md"),
    # ------------------------------------------------------------------ xresponse
    Flow("xresponse-prep", "xresponse", "pick and prepare records for an interactive preview",
         "Shows the first records of the file (policy, letter code, form, company), pre-flights it, "
         "writes zero/one/many variants of the repeating section and adds an interactive matrix row.",
         [S(["tools", "run", "xml-peek", "{FILE}", "--count", "5"], "which records are in the file"),
          S(["pf", "validate", "{FILE}"], "safe to use as a fixture"),
          S(["data", "scenarios", "{FILE}", "--xpath", "{REPEAT}", "--out", "{CORPUS_ROOT}/scenarios/{TEMPLATE}",
             "--counts", "0,1,3"], "the three shapes conditional sections break on"),
          S(["matrix", "add", "--template", "{TEMPLATE}", "--workflow", "interactive", "--environment", "DEV",
             "--scenario", "preview 0/1/many {REPEAT}", "--baseline-reference", "corpus/baseline/{TEMPLATE}"],
            "the case to record against"),
          S(None, "render", manual="In xResponse: preview each variant, record template version, record ID, time "
                                   "and request ID, save output to corpus/candidate/{TEMPLATE}/")],
         [P("TEMPLATE", "template ID", None, "T014"), P("FILE", "masked record XML", "{DEFAULT_SAMPLE}"),
          P("REPEAT", "XPath of the repeating section", "//Policy_Tables/Policy_Table")],
         "runbooks/stages/S4-render.md"),
    Flow("xresponse-check", "xresponse", "compare a saved preview with its baseline",
         "Semantic XML diff of the preview against the baseline, then the full comparison for the "
         "template folder. Record the result with just pass / fail.",
         [S(["pf", "diff", "{BASELINE_DIR}/{TEMPLATE}/{XML}", "{CANDIDATE_DIR}/{TEMPLATE}/{XML}"], "field-level answer"),
          S(["compare", "{BASELINE_DIR}", "{CANDIDATE_DIR}", "--out", "{REPORTS}/{TEMPLATE}-compare-{STAMP}"],
            "XML, PDF text and pages; this folder is your evidence")],
         [P("TEMPLATE", "template ID", None, "T014"), P("XML", "XML file name inside the template folder", "policy.xml")],
         "runbooks/stages/S5-compare.md"),
    # ------------------------------------------------------------------ batch
    Flow("cp0", "batch", "batch checkpoint 0, before the drop: validate, split, seal, log",
         "Pre-flights the whole input, splits it one record per file, seals the records with a manifest "
         "(so 'records in' is countable later) and logs job, file and delivery suppression.",
         [S(["pf", "validate", "{FILE}", "-r", "{REPORTS}/batch-{TEMPLATE}-{STAMP}/cp0"], "zero errors or known findings only"),
          S(["pf", "split", "{FILE}", "-o", "{REPORTS}/batch-{TEMPLATE}-{STAMP}/records"], "one file per record"),
          S(["pf", "manifest", "create", "{REPORTS}/batch-{TEMPLATE}-{STAMP}/records",
             "{REPORTS}/batch-{TEMPLATE}-{STAMP}/input-manifest.json"], "records in = files in the manifest"),
          S(["log", "--kind", "run", "CP0 {TEMPLATE}: job {JOB}, file {FILE}, delivery suppressed: {SUPPRESSED}"],
            "the traceable record of the drop")],
         [P("FILE", "the input file you will drop (unique, timestamped name)", None, "T014_20261214_1012.xml"),
          P("TEMPLATE", "template ID", None, "T014"), P("JOB", "job definition name", "unknown"),
          P("SUPPRESSED", "who confirmed delivery suppression", "CONFIRM")],
         "runbooks/daily/05-batch-intake-and-logs.md"),
    Flow("timings", "batch", "per-job and per-document timings from saved logs, job history or output folders",
         "Read-only. Turns evidence you already saved (Liberty or batch logs, a job-history CSV export, or "
         "output/archive folders) into one row per job: documents, wall time, documents per minute, median, "
         "p95 and max per document, the longest gap between documents, and which publish/deploy windows the "
         "job overlapped. Writes documents.csv, jobs.csv and report.md to a new reports folder. It never "
         "restarts, replays, submits or moves anything. Use it with runbooks/DEV-SLOWNESS-CHECKLIST.md.",
         [S(["timings", "jobs", "{EVIDENCE}", "--source", "{SOURCE}", "--deploys", "{DEPLOYS}", "--out", "{REPORTS}/timings-{STAMP}"],
            "per-job table with deploy overlaps (H1)", when="DEPLOYS"),
          S(["timings", "jobs", "{EVIDENCE}", "--source", "{SOURCE}", "--out", "{REPORTS}/timings-{STAMP}"], "per-job table", when="!DEPLOYS")],
         [P("EVIDENCE", "a log file or folder, a job-history CSV, or an output folder (one subfolder per job)", None,
            "evidence/messages.log"),
          P("DEPLOYS", "CSV of publish windows: start,end,label", "", "evidence/deploys.csv"),
          P("SOURCE", "auto, logs, csv or files (a folder of logs needs logs)", "auto", "logs")],
         "runbooks/TIMINGS.md"),
    Flow("timings-compare", "batch", "slow job vs fast job: per-document, per-template and gaps, with H1-H5 hints",
         "Read-only. Puts a slow job next to a normal one from the same evidence: wall time, documents per "
         "minute, per-document median/p95/max, longest gap, and per-template medians. Prints inferred hints: "
         "overlap with deploys (H1), uniform per-document slowdown (H1-H4), waiting between documents (H3/H4) "
         "or one template much slower (H5). Writes compare.json and report.md to a new reports folder.",
         [S(["timings", "compare", "{EVIDENCE}", "--source", "{SOURCE}", "--slow", "{SLOW}", "--fast", "{FAST}", "--deploys", "{DEPLOYS}",
             "--out", "{REPORTS}/timings-compare-{STAMP}"], "side by side with deploy overlaps", when="DEPLOYS"),
          S(["timings", "compare", "{EVIDENCE}", "--source", "{SOURCE}", "--slow", "{SLOW}", "--fast", "{FAST}",
             "--out", "{REPORTS}/timings-compare-{STAMP}"], "side by side", when="!DEPLOYS")],
         [P("EVIDENCE", "same evidence as the timings target", None, "evidence/messages.log"),
          P("SLOW", "job ID of the slow run", None, "J200"), P("FAST", "job ID of a normal run", None, "J100"),
          P("DEPLOYS", "CSV of publish windows: start,end,label", "", "evidence/deploys.csv"),
          P("SOURCE", "auto, logs, csv or files (a folder of logs needs logs)", "auto", "logs")],
         "runbooks/TIMINGS.md"),
    Flow("cp1", "batch", "batch checkpoint 1, pickup: reconcile input, archive and output folders",
         "Matches files by key across the three folders: waiting, stuck_in_input, complete, "
         "archived_no_output, output_no_archive. Repeat every few minutes. Never drop a second copy.",
         [S(["ops", "reconcile", "--input", "{INPUT}", "--archive", "{ARCHIVE}", "--output", "{OUTPUT}",
             "--glob", "{GLOB}", "--key", "{KEY}", "--stale", "{STALE}"], "exit 1 while anything is not complete")],
         [P("INPUT", "input folder", None, "\\\\devpfish02\\data\\in"), P("ARCHIVE", "archive folder", None, "\\\\devpfish02\\data\\archive"),
          P("OUTPUT", "output folder", None, "\\\\devpfish02\\data\\out"), P("GLOB", "file pattern", "*"),
          P("KEY", "regex with one group for the matching key", "(.+)"), P("STALE", "minutes before input counts as stuck", "30")],
         "runbooks/daily/05-batch-intake-and-logs.md"),
    Flow("cp2", "batch", "batch checkpoint 2, terminal state: logs since the drop",
         "Scans the logs from the drop time for batch-breaking signatures and logs the job outcome.",
         [S(["ops", "logscan", "{LOGS}", "--since", "{SINCE}"], "first signature after the drop is the lead"),
          S(["log", "--kind", "run", "CP2 {TEMPLATE}: job {JOB} ended {STATUS}"], "the outcome, in your words")],
         [P("LOGS", "log folder", None, "reports/logs/2026-12-14"), P("SINCE", "drop time, ISO", None, "2026-12-14T10:12"),
          P("TEMPLATE", "template ID", None, "T014"), P("JOB", "job ID", "unknown"), P("STATUS", "terminal state", "CONFIRM")],
         "runbooks/daily/05-batch-intake-and-logs.md"),
    Flow("cp3", "batch", "batch checkpoint 3, output: verify and compare against the baseline",
         "pf verify pairs outputs by name and checks pages, fonts, index fields and job summary; compare "
         "checks XML, PDF text and pages. Reconcile: records in = archived = outputs + rejects.",
         [S(["pf", "verify", "{BASELINE_DIR}/{TEMPLATE}", "{CANDIDATE_DIR}/{TEMPLATE}", "-r",
             "{REPORTS}/batch-{TEMPLATE}-{STAMP}/cp3"], "VF findings"),
          S(["compare", "{BASELINE_DIR}", "{CANDIDATE_DIR}", "--out", "{REPORTS}/batch-{TEMPLATE}-{STAMP}/compare"],
            "evidence folder for just pass / just fail")],
         [P("TEMPLATE", "template ID", None, "T014")], "runbooks/daily/05-batch-intake-and-logs.md"),
    # ------------------------------------------------------------------ samples
    Flow("sample", "samples", "mask a real file (jumpbox), validate it, and compare its shape with the reference sample",
         "Deterministic masking with DGH_MASK_SALT, then pre-flight, then a structural profile diff. "
         "New paths in the diff mean the inferred XSD needs regenerating (just xsd).",
         [S(["pf", "mask", "{RAW}", "-o", "{SAMPLES}/{NAME}.masked.xml"], "real values replaced consistently"),
          S(["pf", "validate", "{SAMPLES}/{NAME}.masked.xml"], "the only expected finding today is XP014 Scanline"),
          S(["pf", "profile-diff", "{DEFAULT_SAMPLE}", "{SAMPLES}/{NAME}.masked.xml"], "new or dropped paths"),
          S(None, "check", manual="Open {SAMPLES}/{NAME}.masked.xml and search for one real name and one real "
                                  "policy number before it leaves the jumpbox")],
         [P("RAW", "real file under samples/raw/", None, "engagements/aaalife/samples/raw/T002_policy.xml"),
          P("NAME", "short name for the masked copy", None, "T002_policy")], "runbooks/daily/06-refresh-test-data.md"),
    Flow("xsd", "samples", "regenerate the inferred XSD from every masked sample",
         "Required = present in every sample, repeats unbounded, a repeat seen N times still only "
         "requires 1. Review the git diff before gating on it.",
         [S(["pf", "infer-xsd", "{SAMPLES}", "-o", "{XSD}"], "describes the samples, not the contract"),
          S(["pf", "validate", "{SAMPLES}"], "samples must still validate")]),
    Flow("corpus", "samples", "synthetic corpus + zero/one/many scenarios + letter-code coverage",
         "Generates COUNT synthetic documents shaped like the sample (same seed, same files), the "
         "repeat-count variants, and a count of letter/form combinations covered.",
         [S(["data", "synth", "{SAMPLE}", "--out", "{CORPUS_ROOT}/synthetic-{STAMP}", "--count", "{COUNT}", "--seed", "{SEED}"],
            "volume with realistic variation"),
          S(["data", "scenarios", "{SAMPLE}", "--xpath", "{REPEAT}", "--out", "{CORPUS_ROOT}/scenarios-{STAMP}", "--counts", "0,1,3"],
            "edge shapes"),
          S(["tools", "run", "letter-codes", "{CORPUS_ROOT}/synthetic-{STAMP}"], "which combinations you now cover")],
         [P("SAMPLE", "masked sample", "{DEFAULT_SAMPLE}"), P("COUNT", "documents", "50"), P("SEED", "random seed", "1"),
          P("REPEAT", "XPath of the repeating section", "//Policy_Tables/Policy_Table")],
         "runbooks/daily/06-refresh-test-data.md"),
    Flow("rehearsal-data", "samples", "inject rehearsal defects into a copy of a corpus (never client evidence)",
         "Mutates COUNT documents into known defect shapes and writes the register and answers beside the "
         "copy, not into tracker/. Use for drills and for checking the tools still catch things.",
         [S(["data", "inject", "{SRC}", "--out", "{SRC}-rehearsal-{STAMP}", "--count", "{COUNT}", "--seed", "{SEED}"],
            "register marked found_in=rehearsal")],
         [P("SRC", "corpus folder to copy", None, "engagements/aaalife/corpus/synthetic-20261214-0900"),
          P("COUNT", "documents to mutate", "10"), P("SEED", "random seed", "7")]),
    # ------------------------------------------------------------------ stages
    Flow("stage-baseline", "stage", "S1: scope from the document list, inventory, seal the baselines",
         "Regenerates the migration plan and the inventory classification, then seals corpus/baseline "
         "with a manifest. A changed baseline invalidates every PASS that used it.",
         [S(["migrate", "plan"], "confirm-scope and retire-candidate rows need a person"),
          S(["inventory", "import", "{DOCLIST}", "--out", "{REPORTS}/inventory-{STAMP}"], "families and roles"),
          S(["pf", "manifest", "create", "{BASELINE_DIR}", "{REPORTS}/baseline-manifest.json"], "seal", when="HAVE_BASELINE")],
         [], "runbooks/stages/S1-baseline.md"),
    Flow("stage-preflight", "stage", "S2: pre-flight a folder of fixtures with full reports",
         "JSON, JUnit and HTML reports. Exit 0 or a defect/BLOCKED row for each failing fixture.",
         [S(["pf", "validate", "{DIR}", "-r", "{REPORTS}/preflight-{STAMP}"], "XP codes; dgh pf explain CODE")],
         [P("DIR", "fixtures folder or file", "{SAMPLES}")], "runbooks/stages/S2-preflight.md"),
    Flow("stage-map", "stage", "S3: mapping proof (same as map-check) plus the Designer checkpoint",
         "Proves the mapping on the sample and corpus; the Designer migration itself is manual.",
         [S(["map", "apply", "{MAPPING}", "{SAMPLE}", "--out", "{REPORTS}/mapped-{STAMP}.xml"], "issues per field"),
          S(["pf", "diff", "{SAMPLE}", "{REPORTS}/mapped-{STAMP}.xml"], "differences come from your edits"),
          S(None, "designer", manual="Migrate/compile in the DEV Designer profile; then: just design-checkin TEMPLATE=.. VERSION=.. EFFECT=..")],
         [P("SAMPLE", "masked sample", "{DEFAULT_SAMPLE}")], "runbooks/stages/S3-migrate-and-map.md"),
    Flow("stage-render", "stage", "S4: render checkpoint (manual in xResponse or batch)",
         "Prints the render checklist. Rendering is done in xPression, never by dgh.",
         [S(None, "render", manual="Interactive: just xresponse-prep. Batch: just cp0 / cp1 / cp2. Save outputs to "
                                   "corpus/candidate/<template>/ with version, record, time and request/job ID")],
         [], "runbooks/stages/S4-render.md"),
    Flow("stage-compare", "stage", "S5: check the baseline seal, compare and verify the whole wave",
         "Manifest check first (a changed baseline stops the flow), then compare and verify into "
         "timestamped report folders that become the evidence references.",
         [S(["pf", "manifest", "check", "{BASELINE_DIR}", "{REPORTS}/baseline-manifest.json"], "baseline unchanged",
            when="HAVE_MANIFEST"),
          S(["compare", "{BASELINE_DIR}", "{CANDIDATE_DIR}", "--out", "{REPORTS}/compare-{STAMP}"], "per-template differences"),
          S(["pf", "verify", "{BASELINE_DIR}", "{CANDIDATE_DIR}", "-r", "{REPORTS}/verify-{STAMP}"], "pages, fonts, index")],
         [], "runbooks/stages/S5-compare.md"),
    Flow("stage-triage", "stage", "S6: clusters first, then the retest comparison",
         "Shows defect clusters so a shared cause is fixed once, then reruns the comparison after a "
         "fix. Record each case with just pass / fail / blocked.",
         [S(["jira", "summary"], "is this already a cluster"),
          S(["defects", "check", "{TRACKER}"], "client defect register is consistent"),
          S(["compare", "{BASELINE_DIR}", "{CANDIDATE_DIR}", "--out", "{REPORTS}/retest-{STAMP}"], "retest evidence")],
         [], "runbooks/stages/S6-triage-fix-retest.md"),
    Flow("stage-signoff", "stage", "S7: matrix consistency and coverage for sign-off",
         "Every row PASS or APPROVED_DIFFERENCE and the matrix clean before a reviewer signs.",
         [S(["matrix", "list", "--template", "{TEMPLATE}"], "the rows the reviewer will see", when="TEMPLATE"),
          S(["matrix", "check"], "0 problem(s)"), S(["matrix", "coverage"], "templates passing vs target")],
         [P("TEMPLATE", "template ID (optional)", "")], "runbooks/stages/S7-signoff.md"),
    Flow("stage-promote", "stage", "S8: TEST promotion checkpoint",
         "TEST needs its own confirmed reference and workspace. Until then S8 is BLOCKED (gate CORE-712).",
         [S(["jira", "summary"], "CORE-712 state and blockers"),
          S(None, "promote", manual="Create the TEST workspace (dgh ws init), audit it, promote signed-off versions "
                                    "through the release owner, smoke one case per workflow with ENV=TEST")],
         [], "runbooks/stages/S8-promote-to-test.md"),
    # ------------------------------------------------------------------ gates
    Flow("audit", "gate", "E1: full read-only DEV audit, diffed against the previous run",
         "Runs all checks in audit/dev.toml into reports/audit/dev-STAMP and, when an earlier run "
         "exists, prints improved / regressed / new against it. Export DGP_SQL_USER and "
         "DGP_SQL_PASSWORD in the shell for the SQL checks.",
         [S(["audit", "plan", "{AUDIT}"], "what will be checked"),
          S(["audit", "run", "{AUDIT}", "--out", "{REPORTS}/audit/dev-{STAMP}"], "the report"),
          S(["audit", "diff", "{PREV_AUDIT}", "{REPORTS}/audit/dev-{STAMP}"], "what changed since last time", when="PREV_AUDIT")],
         [], "runbooks/stages/E1-environment-audit.md"),
    Flow("gate", "gate", "E2: rehearsal gate on synthetic data (all six stages)",
         "doctor, corpus with injected rehearsal defects, pre-flight, parity compare, tracker status, "
         "register check. worst=2 is expected in a rehearsal (deliberately unparseable files).",
         [S(["gate", "--count", "{COUNT}", "--seed", "{SEED}", "--inject", "{INJECT}"], "summary.json in reports/gate-rehearsal-*")],
         [P("COUNT", "documents", "100"), P("SEED", "random seed", "1"), P("INJECT", "rehearsal defects", "21")],
         "runbooks/stages/E2-rehearsal-gate.md"),
    Flow("gates", "gate", "E3: promotion gates in order with blockers, and the pace check",
         "Jira gates CORE-588 to CORE-716 with owners and blockers, then the migration plan with the "
         "TEST/UAT/cutover reserve.",
         [S(["jira", "summary"], "gate order and blockers"), S(["migrate", "plan", "--reserve", "{RESERVE}"], "is the pace possible")],
         [P("RESERVE", "business days held back before the deadline", "3")], "runbooks/stages/E3-test-uat-cutover.md"),
    Flow("practice", "gate", "weekly drill: 48-template triage lab, audit demo",
         "Builds the lab, injects hidden defects, composes and compares. Triage each non-PASS ID into "
         "answers/my_diagnosis.csv, then score with dgh data score.",
         [S(["data", "lab-round", "{REPORTS}/lab-{STAMP}", "--count", "48", "--seed", "{SEED}"], "the drill"),
          S(["audit", "demo"], "audit against a fake environment: fail, fix, diff")],
         [P("SEED", "random seed", "5")], "runbooks/stages/E2-rehearsal-gate.md"),
]

BY_NAME = {f.name: f for f in FLOWS}

# What each underlying dgh command is responsible for (shown by `dgh flow guide --all`).
COMMANDS = [
    ("today", "snapshot + dashboard + stand-up draft (--save writes reports/standup-*.md)"),
    ("dash", "terminal dashboard: KPIs, coverage, burn-up, defects, Jira, gates, today's impact"),
    ("snapshot", "record today's metrics in journal/snapshots.csv (idempotent per day)"),
    ("standup", "markdown stand-up from journal events and snapshot deltas"),
    ("log", "append a journal event (note, run, fix, defect, blocker, decision, meeting, access)"),
    ("ws show / ws init", "resolve and print the workspace / create a new one"),
    ("sync pack|verify|plan|apply", "sealed zip transfer between machines; journals merge"),
    ("matrix add|set|list|check|coverage", "the validation matrix: rows, statuses with rules, coverage"),
    ("defects check", "client defect register consistency"),
    ("tracker init|status", "inventory/defects CSVs and status from a parity report"),
    ("jira summary", "Jira CSV exports: buckets, gates in order, overdue, unassigned, clusters"),
    ("migrate plan", "migration path: action, priority, wave and planned date per family"),
    ("inventory import", "classify the repository document list into families and roles"),
    ("timings jobs|compare", "read-only per-job/per-document timings from logs, job history or output folders; slow vs fast"),
    ("pf validate", "pre-flight: bytes, parser limits, XSD, fields, business rules (XP codes)"),
    ("pf profile / profile-diff / infer-xsd", "structural fingerprint, shape comparison, schema inference"),
    ("pf mask", "deterministic pseudonymisation with DGH_MASK_SALT"),
    ("pf normalize / split / transform", "fix fixture bytes, one record per file, apply XSLT"),
    ("pf diff", "semantic XML diff with ignore paths, sorting, numeric tolerance"),
    ("pf verify", "output verification: pairing, pages, fonts, index, job summary (VF codes)"),
    ("pf manifest create|check", "seal a folder with SHA-256 / detect any change"),
    ("pf regress", "inputs + v4.6 + v23.4 outputs in one report"),
    ("pf explain", "what a finding code means and the usual fix"),
    ("compare", "per-template XML/PDF comparison with masks (docgenplus parity report)"),
    ("data synth|scenarios|inject", "synthetic corpus, repeat-count variants, rehearsal defects"),
    ("data lab-corpus|lab-inject|lab-round|score", "48-template triage drill and scoring"),
    ("map scaffold|apply|coverage", "CSV mapping specs with transforms and [] repeats"),
    ("engine compose|parity", "XSLT composition analogue and its comparison"),
    ("design / author / compose / respond", "CCM practice lab (not xPression packages)"),
    ("xml validate|diff, xsl lint|run", "low-level XML and XSLT helpers"),
    ("audit plan|run|diff|demo", "read-only environment audit with Jira-tagged checks"),
    ("ops logscan / reconcile", "log signatures / input-archive-output reconciliation"),
    ("watch scan|run|status|ack|ticket", "continuous defect detection: clustered findings, new-vs-known ledger, digest, tickets"),
    ("tools list|info|run|new", "self-describing helper scripts in tools/"),
    ("gate", "six-stage rehearsal or real gate"),
    ("doctor", "toolchain and environment fingerprint"),
    ("flow", "these named workflows (what make and just call)"),
]


# --------------------------------------------------------------------------- variables and execution

def base_vars(ws: workspace.Workspace | None) -> dict[str, str]:
    now = dt.datetime.now()
    v = {"STAMP": now.strftime("%Y%m%d-%H%M%S"), "TODAY": now.date().isoformat(),
         "HOME": str(Path.home()), "REPO": str(workspace.REPO)}
    if ws is not None:
        rep = ws.paths.get("reports") or ws.root / "reports"
        v.update({"WS": str(ws.root), "REPORTS": str(rep),
                  "BASELINE_DIR": str(ws.paths.get("baseline") or ws.root / "corpus" / "baseline"),
                  "CANDIDATE_DIR": str(ws.paths.get("candidate") or ws.root / "corpus" / "candidate"),
                  "CORPUS_ROOT": str(ws.root / "corpus"), "SAMPLES": str(ws.root / "samples"),
                  "TRACKER": str(ws.paths.get("tracker") or ws.root / "tracker"),
                  "MAPPING": str(ws.path("mapping") or ""), "XSD": str(ws.path("xsd") or ""),
                  "AUDIT": str(ws.path("audit") or ""), "DOCLIST": str(ws.path("doclist") or "")})
        samples = sorted((ws.root / "samples").glob("*.masked.xml"))
        v["DEFAULT_SAMPLE"] = str(samples[0]) if samples else ""
        v["HAVE_BASELINE"] = "1" if Path(v["BASELINE_DIR"]).is_dir() else ""
        v["HAVE_MANIFEST"] = "1" if (Path(v["REPORTS"]) / "baseline-manifest.json").exists() else ""
        prev = sorted((Path(v["REPORTS"]) / "audit").glob("dev-*")) if (Path(v["REPORTS"]) / "audit").is_dir() else []
        v["PREV_AUDIT"] = str(prev[-1]) if prev else ""
    return v


def _fill(text: str, values: dict[str, str]) -> str:
    out = text
    for _ in range(3):  # defaults may refer to other variables
        for k, val in values.items():
            out = out.replace("{" + k + "}", val)
    return out


def resolve(flow: Flow, given: dict[str, str], ws: workspace.Workspace | None) -> dict[str, str]:
    values = base_vars(ws)
    for p in flow.params:
        if given.get(p.name, "") != "":
            values[p.name] = given[p.name]
        elif p.default is not None:
            values[p.name] = _fill(p.default, values)
    for k, val in given.items():  # extra variables (for example SINCE on logs) are allowed
        if val != "":
            values.setdefault(k, val)
    missing = [p.name for p in flow.params if p.default is None and not values.get(p.name)]
    if missing:
        raise ValueError(f"flow {flow.name} needs {', '.join(missing)}\n" + usage(flow))
    return values


def _active(step: Step, values: dict[str, str]) -> bool:
    if step.windows_only and os.name != "nt":
        return False
    if step.when.startswith("!"):
        return not values.get(step.when[1:])
    return not step.when or bool(values.get(step.when))


def _quote(arg: str) -> str:
    return f'"{arg}"' if (" " in arg or not arg) else arg


def run_flow(flow: Flow, given: dict[str, str], ws: workspace.Workspace | None, dry_run: bool = False,
             out=None) -> int:
    from . import cli
    out = out or sys.stdout
    values = resolve(flow, given, ws)
    worst = 0
    total = sum(1 for s in flow.steps if _active(s, values))
    n = 0
    print(f"== flow {flow.name}: {flow.summary}", file=out)
    for step in flow.steps:
        if not _active(step, values):
            continue
        n += 1
        if step.argv is None:
            print(f"\n-- {n}/{total} MANUAL: {_fill(step.manual, values)}", file=out)
            continue
        argv = [_fill(a, values) for a in step.argv]
        # drop option pairs whose value came out empty (optional parameters left blank)
        clean: list[str] = []
        i = 0
        while i < len(argv):
            if argv[i].startswith("--") and i + 1 < len(argv) and argv[i + 1] == "":
                i += 2
                continue
            clean.append(argv[i])
            i += 1
        print(f"\n-- {n}/{total} dgh {' '.join(_quote(a) for a in clean)}", file=out)
        print(f"   why: {step.why}", file=out)
        if dry_run:
            continue
        out.flush()
        try:
            rc = cli.main(clean)
        except SystemExit as e:  # argparse usage errors
            rc = int(e.code or 0) if isinstance(e.code, int) else 2
        rc = rc or 0
        if rc:
            print(f"   exit {rc} ({'findings' if rc == 1 else 'error'})", file=out)
        worst = max(worst, rc)
        if rc >= 2:
            print("   stopping: a step failed to run; fix it and rerun the flow", file=out)
            break
        if rc == 1 and step.argv[:2] == ["sync", "verify"]:
            print("   stopping: the bundle did not verify", file=out)
            break
        if rc == 1 and step.argv[:3] == ["pf", "manifest", "check"]:
            print("   stopping: the baseline changed since it was sealed", file=out)
            break
    print(f"\n== {flow.name} done: worst exit {worst} (0 pass, 1 findings, 2 error)", file=out)
    return worst


# --------------------------------------------------------------------------- listing and guide

def usage(flow: Flow) -> str:
    req = [p for p in flow.params if p.default is None]
    opt = [p for p in flow.params if p.default is not None]

    def ex(p):
        e = p.example or p.default or p.name.lower()
        return f'{p.name}="{e}"' if " " in e else f"{p.name}={e}"
    def pos(p):
        e = p.example or p.name.lower()
        return f'"{e}"' if " " in e else e
    make = " ".join(["make", flow.name] + [ex(p) for p in req])
    just = " ".join(["just", flow.name] + [pos(p) for p in req])
    dgh = " ".join(["dgh flow", flow.name] + [ex(p) for p in req])
    lines = [f"  make:  {make}", f"  just:  {just}", f"  dgh:   {dgh}"]
    if opt:
        lines.append("  optional: " + ", ".join(f"{p.name}={p.default or '(blank)'}" for p in opt))
    return "\n".join(lines)


def listing() -> str:
    lines = []
    for g, title in GROUPS:
        fl = [f for f in FLOWS if f.group == g]
        if not fl:
            continue
        lines.append(f"\n{title}")
        for f in fl:
            req = " ".join(f"{p.name}=" for p in f.params if p.default is None)
            lines.append(f"  {f.name:<16} {f.summary}" + (f"  [{req.strip()}]" if req else ""))
    lines.append("\nmake <name> KEY=VALUE ...   |   just <name> KEY=VALUE ...   |   dgh flow <name> KEY=VALUE ...")
    lines.append("Details: make guide / just guide (all), or make guide FLOW=<name> / just guide <name>.")
    return "\n".join(lines).lstrip("\n") + "\n"


def _wrap(text: str, indent: str = "  ", width: int = 96) -> str:
    return textwrap.fill(text, width=width, initial_indent=indent, subsequent_indent=indent)


def guide_one(flow: Flow, ws: workspace.Workspace | None) -> str:
    values = base_vars(ws)
    for p in flow.params:
        values.setdefault(p.name, f"<{p.name}>")
        if p.default:
            values[p.name] = _fill(p.default, values)
    lines = [f"{flow.name}  ({dict(GROUPS)[flow.group]})", "-" * 96, _wrap(flow.responsibility), ""]
    if flow.params:
        lines.append("  Parameters")
        for p in flow.params:
            kind = "required" if p.default is None else f"default {p.default or '(blank)'}"
            lines.append(f"    {p.name:<13} {p.help} ({kind})" + (f", e.g. {p.example}" if p.example else ""))
        lines.append("")
    lines.append("  Steps")
    for i, s in enumerate(flow.steps, 1):
        cond = " (Windows only)" if s.windows_only else (f" (only when {s.when.lstrip('!')} is "
                                                          f"{'blank' if s.when.startswith('!') else 'set'})" if s.when else "")
        if s.argv is None:
            lines.append(f"    {i}. MANUAL{cond}: {s.manual}")
        else:
            lines.append(f"    {i}. dgh {' '.join(_quote(a) for a in s.argv)}{cond}")
            lines.append(f"       {s.why}")
    lines += ["", "  Run it", usage(flow)]
    if flow.runbook:
        lines.append(f"  runbook: {flow.runbook}")
    return "\n".join(lines) + "\n"


def guide(ws: workspace.Workspace | None, name: str | None = None) -> str:
    if name:
        if name not in BY_NAME:
            raise ValueError(f"no flow {name!r}; try: dgh flow list")
        return guide_one(BY_NAME[name], ws)
    head = textwrap.dedent("""\
        docgenhandler developer guide: make / just targets
        ================================================================================================
        Every target is a named flow: a fixed sequence of dgh commands with a reason for each step.
        make, just and `dgh flow` run the same code, on Windows (jumpbox, CloudPC) and WSL alike.

          make takes every parameter as KEY=VALUE:  make case TEMPLATE=T014 WORKFLOW=batch SCENARIO="3 riders"
          just takes required parameters in order, optional ones as KEY=VALUE:
                                                    just case T014 batch "3 riders" VERSION=3
          See the commands without running them: add DRY=1 (make and just alike).
          Exit codes: 0 pass, 1 findings (read them), 2 a step could not run (the flow stops there).
          make reports a findings run as 'Error 1' and just as 'failed with exit code 1': that is
          the findings signal, not a crash. Read the step output above it.
          Windows: install make (winget install ezwinports.make) or just (winget install Casey.Just);
          both call dgh.cmd, so the same targets work in PowerShell, cmd and WSL.
          Placeholders like {REPORTS} and {STAMP} are filled from the workspace and the clock:
        """)
    v = base_vars(ws)
    keys = ["WS", "REPORTS", "BASELINE_DIR", "CANDIDATE_DIR", "SAMPLES", "DEFAULT_SAMPLE", "MAPPING", "AUDIT", "STAMP"]
    head += "\n".join(f"            {{{k}}} = {v.get(k, '')}" for k in keys) + "\n"
    parts = [head]
    for g, title in GROUPS:
        fl = [f for f in FLOWS if f.group == g]
        if not fl:
            continue
        parts.append(f"\n################ {title.upper()} ################\n")
        for f in fl:
            parts.append(guide_one(f, ws))
    parts.append("\n################ UNDERLYING DGH COMMANDS ################\n")
    parts += [f"  dgh {c:<40} {d}\n" for c, d in COMMANDS]
    parts.append("\n  dgh COMMAND -h shows every option. Runbooks: runbooks/README.md, runbooks/FIELD-GUIDE.md.\n")
    parts.append("\n################ TOOLKIT HOUSEKEEPING (make/just only) ################\n")
    parts.append(textwrap.dedent("""\
          setup     create .venv, install lxml (+pypdf), editable install, doctor, tests (scripts/setup.*)
          test      run the unittest suite (writes only to temp folders)
          guide     this guide; guide FLOW=<name> (make) or guide <name> (just) for one flow
          list      one line per target (also: make help, just --list)
          sync-files  regenerate Makefile and justfile from the flow catalogue (dgh flow export ...)
        """))
    return "".join(parts)


# --------------------------------------------------------------------------- Makefile / justfile

GENERATED = "Generated by `dgh flow export make|just` from docgenhandler/flows.py. Edit the flows, then regenerate."


def export_make() -> str:
    names = [f.name for f in FLOWS]
    lines = [
        "# docgenhandler Makefile: daily and stage workflows for GNU make (WSL, Linux, or Windows with make.exe).",
        f"# {GENERATED}",
        "#",
        "#   make                     list targets            make guide            developer guide (all targets)",
        "#   make guide FLOW=cp0      guide for one target    make <target> DRY=1   show commands, run nothing",
        "#   make case TEMPLATE=T014 WORKFLOW=batch SCENARIO=\"3 riders, NY\"",
        "",
        "ifeq ($(OS),Windows_NT)",
        "  DGH := dgh.cmd",
        "  PY := $(if $(wildcard .venv/Scripts/python.exe),.venv\\Scripts\\python.exe,py -3)",
        "  SETUP := powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\setup.ps1",
        "else",
        "  DGH := bash bin/dgh",
        "  PY := $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)",
        "  SETUP := scripts/setup.sh",
        "endif",
        "",
        "# every KEY=VALUE given on the make command line is passed to the flow",
        "ARGS := $(foreach v,$(sort $(.VARIABLES)),$(if $(filter command line,$(origin $(v))),$(v)=\"$($(v))\"))",
        "",
        "FLOWS := " + " \\\n  ".join(" ".join(names[i:i + 8]) for i in range(0, len(names), 8)),
        "",
        ".DEFAULT_GOAL := help",
        ".PHONY: help list guide doctor-tree setup test sync-files $(FLOWS)",
        "",
        "# if dgh cannot run a flow, check whether the checkout is a partial update (exit stays non-zero)",
        "help list:",
        "	@$(DGH) flow list || $(PY) -m docgenhandler.release --after-failure",
        "",
        "guide:",
        "	@$(DGH) flow guide $(if $(FLOW),$(FLOW),) || $(PY) -m docgenhandler.release --after-failure",
        "",
        "doctor-tree:",
        "	@$(PY) -m docgenhandler.release",
        "",
        "setup:",
        "	$(SETUP)",
        "",
        "test:",
        "	@$(DGH) selftest",
        "",
        "sync-files:",
        "	@$(DGH) flow export make --write",
        "	@$(DGH) flow export just --write",
        "",
        "$(FLOWS):",
        "	@$(DGH) flow $@ $(ARGS)",
        "",
    ]
    return "\n".join(lines)


def export_just() -> str:
    lines = [
        "# docgenhandler justfile: daily and stage workflows (Windows PowerShell, WSL, Linux, macOS).",
        f"# {GENERATED}",
        "#",
        "#   just                    list recipes           just guide             developer guide (all recipes)",
        "#   just guide cp0          guide for one recipe   just <recipe> ... DRY=1   show commands, run nothing",
        "#   just case T014 batch \"3 riders, NY\" VERSION=3",
        "# Required parameters are positional, in order; optional ones are KEY=VALUE.",
        "",
        'set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command"]',
        "",
        'dgh := if os_family() == "windows" { \'.\\dgh.cmd\' } else { "bash bin/dgh" }',
        "",
        'py := if os_family() == "windows" { if path_exists(".venv/Scripts/python.exe") == "true" { \'.venv\\Scripts\\python.exe\' } else { "py -3" } } else { if path_exists(".venv/bin/python") == "true" { ".venv/bin/python" } else { "python3" } }',
        "",
        "# one line per recipe",
        "default: list",
        "",
        "# one line per recipe (on failure, checks whether the checkout is a partial update)",
        "[unix]",
        "list:",
        "    @{{dgh}} flow list || {{py}} -m docgenhandler.release --after-failure",
        "",
        "# one line per recipe (on failure, checks whether the checkout is a partial update)",
        "[windows]",
        "list:",
        "    @{{dgh}} flow list; if ($LASTEXITCODE -ne 0) { {{py}} -m docgenhandler.release --after-failure; exit 2 }",
        "",
        "# the developer guide: every recipe, its responsibility, parameters and steps",
        "[unix]",
        'guide FLOW="":',
        "    @{{dgh}} flow guide {{FLOW}} || {{py}} -m docgenhandler.release --after-failure",
        "",
        "# the developer guide: every recipe, its responsibility, parameters and steps",
        "[windows]",
        'guide FLOW="":',
        "    @{{dgh}} flow guide {{FLOW}}; if ($LASTEXITCODE -ne 0) { {{py}} -m docgenhandler.release --after-failure; exit 2 }",
        "",
        "# does this checkout match the release manifest (detects half-applied updates)",
        "doctor-tree:",
        "    @{{py}} -m docgenhandler.release",
        "",
        "# create .venv, install lxml (+pypdf), editable install, doctor, tests",
        "[windows]",
        "setup:",
        "    powershell -NoProfile -ExecutionPolicy Bypass -File scripts\\setup.ps1",
        "",
        "# create .venv, install lxml (+pypdf), editable install, doctor, tests",
        "[unix]",
        "setup:",
        "    scripts/setup.sh",
        "",
        "# run the unittest suite (temporary folders only)",
        "test:",
        "    @{{dgh}} selftest",
        "",
        "# regenerate Makefile and justfile from the flow catalogue",
        "sync-files:",
        "    @{{dgh}} flow export make --write",
        "    @{{dgh}} flow export just --write",
        "",
    ]
    for g, title in GROUPS:
        fl = [f for f in FLOWS if f.group == g]
        if not fl:
            continue
        lines += [f"# ---------------------------------------------------------------- {title}", ""]
        for f in fl:
            req = [p.name for p in f.params if p.default is None]
            sig = " ".join([f.name] + req + ["*ARGS"])
            call = " ".join(["@{{dgh}} flow", f.name] + [f"{r}={{{{quote({r})}}}}" for r in req] + ["{{ARGS}}"])
            lines += [f"# {f.summary}", f"{sig}:", f"    {call}", ""]
    return "\n".join(lines)


def parse_assignments(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for it in items:
        if "=" not in it:
            raise ValueError(f"expected KEY=VALUE, got {it!r}")
        k, _, v = it.partition("=")
        out[k.strip().upper()] = v
    return out


def capture(flow_name: str, given: dict[str, str], ws, dry_run: bool = True) -> str:
    buf = io.StringIO()
    with redirect_stdout(buf):
        run_flow(BY_NAME[flow_name], given, ws, dry_run=dry_run, out=buf)
    return buf.getvalue()


__all__ = ["export_make", "export_just", "FLOWS", "BY_NAME", "GROUPS", "run_flow", "listing", "guide", "parse_assignments", "usage", "shlex"]
