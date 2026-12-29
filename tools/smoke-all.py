#!/usr/bin/env python3
# @name: smoke-all
# @description: run every dgh command once with valid arguments against the make-mock data and report which ones error
# @usage: smoke-all MOCK_FOLDER OUT_FOLDER [--only NAME]
# @when: after installing or updating docgenhandler, or when a dgh command fails and you need to know if it is the tool or the input
# @tags: testing, release, mock
# @platform: any
"""Exit codes of dgh: 0 pass, 1 findings (expected for many mock inputs), 2 tool or input error.
A step is BROKEN when it exits 2 or prints a Python traceback, and CHECK when it exits 1 but the step
was expected to pass. Each step runs in a scratch copy of the engagement workspace, so nothing in your
real tracker, matrix or journal changes. Writes OUT/smoke.csv and OUT/logs/<step>.txt."""
from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# (step, argv, expected exit codes). {M} = mock folder, {O} = out folder, {R} = repo, {W} = scratch workspace.
STEPS: list[tuple[str, list[str], tuple[int, ...]]] = [
    ("doctor", ["doctor"], (0, 1)),
    ("selftest", ["selftest"], (0,)),
    ("ws show", ["ws", "show"], (0,)),
    ("ws init", ["ws", "init", "{O}/ws-new", "--name", "Mock", "--deadline", "2026-12-31"], (0,)),
    # XML and XSL
    ("xml validate", ["xml", "validate", "{M}/xml/PR_001.xml", "{M}/xml/PR_002.xml"], (0,)),
    ("xml validate (broken)", ["xml", "validate", "{M}/xml-broken/PR_bad_unclosed.xml"], (1,)),
    ("xml diff", ["xml", "diff", "{M}/corpus/baseline/T002/T002_request.xml", "{M}/corpus/candidate/T002/T002_request.xml"], (1,)),
    ("xsl lint", ["xsl", "lint", "{R}/examples/xpkit/xslt/v46_index_to_v234.xsl"], (0, 1)),
    ("xsl run", ["xsl", "run", "{R}/examples/xpkit/xslt/v46_index_to_v234.xsl", "{R}/examples/xpkit/outputs/v46/POL-1002.xml", "{O}/xsl-out.xml"], (0,)),
    ("normalize", ["normalize", "{M}/records/PR_001.json", "{O}/normalized.xml"], (0,)),
    # pre-flight
    ("pf validate", ["pf", "validate", "{M}/xml", "-r", "{O}/pf-validate"], (0, 1)),
    ("pf validate (broken)", ["pf", "validate", "{M}/xml-broken", "-r", "{O}/pf-validate-broken"], (1,)),
    ("pf profile A", ["pf", "profile", "{M}/xml", "-o", "{O}/profile-a.json"], (0,)),
    ("pf profile B", ["pf", "profile", "{M}/xml-broken/PR_long_field.xml", "-o", "{O}/profile-b.json"], (0,)),
    ("pf profile-diff", ["pf", "profile-diff", "{O}/profile-a.json", "{O}/profile-b.json"], (0, 1)),
    ("pf infer-xsd", ["pf", "infer-xsd", "{M}/xml", "-o", "{O}/inferred.xsd"], (0,)),
    ("pf normalize", ["pf", "normalize", "{M}/xml", "-o", "{O}/pf-normalized"], (0,)),
    ("pf split", ["pf", "split", "{M}/xml-batch/Policy_Print_batch.xml", "-o", "{O}/split"], (0,)),
    ("pf mask", ["pf", "mask", "{M}/xml", "-o", "{O}/masked", "--salt", "mock-salt-123"], (0,)),
    ("pf transform", ["pf", "transform", "{R}/examples/xpkit/outputs/v46", "--xslt", "{R}/examples/xpkit/xslt/v46_index_to_v234.xsl", "-o", "{O}/transformed"], (0,)),
    ("pf diff", ["pf", "diff", "{M}/corpus/baseline/T002/T002_request.xml", "{M}/corpus/candidate/T002/T002_request.xml"], (1,)),
    ("pf verify (pdf, ps, txt)", ["pf", "verify", "{M}/corpus/baseline", "{M}/corpus/candidate", "-r", "{O}/pf-verify"], (1,)),
    ("pf words", ["pf", "words", "{M}/corpus/candidate/T003/T003_letter.pdf", "--page", "1"], (0,)),
    ("pf manifest create", ["pf", "manifest", "create", "{M}/corpus/baseline", "{O}/manifest.json"], (0,)),
    ("pf manifest check", ["pf", "manifest", "check", "{M}/corpus/baseline", "{O}/manifest.json"], (0,)),
    ("pf regress", ["pf", "regress", "--inputs", "{R}/examples/xpkit/inputs", "--v46", "{R}/examples/xpkit/outputs/v46", "--v234", "{R}/examples/xpkit/outputs/v234", "-c", "{R}/examples/xpkit/xpkit.config.json", "-r", "{O}/pf-regress"], (0, 1)),
    ("pf explain", ["pf", "explain", "VF013"], (0,)),
    # comparison
    ("compare", ["compare", "{M}/corpus/baseline", "{M}/corpus/candidate", "--out", "{O}/compare"], (1,)),
    ("engine compose A", ["engine", "compose", "{R}/examples/xpkit/xslt/v46_index_to_v234.xsl", "{R}/examples/xpkit/outputs/v46", "--out", "{O}/engine-a"], (0,)),
    ("engine compose B", ["engine", "compose", "{R}/examples/xpkit/xslt/v46_index_to_v234.xsl", "{R}/examples/xpkit/outputs/v46", "--out", "{O}/engine-b"], (0,)),
    ("engine parity", ["engine", "parity", "{O}/engine-a", "{O}/engine-b", "--out", "{O}/engine-parity"], (0,)),
    # test data
    ("data synth", ["data", "synth", "{M}/xml/PR_001.xml", "--out", "{O}/synth", "--count", "5"], (0,)),
    ("data inject", ["data", "inject", "{M}/corpus/baseline", "--out", "{O}/injected", "--count", "2"], (0,)),
    ("data scenarios", ["data", "scenarios", "{M}/xml/PR_001.xml", "--xpath", "//Jurisdiction", "--out", "{O}/scenarios"], (0,)),
    ("data lab-corpus", ["data", "lab-corpus", "{O}/lab"], (0,)),
    ("data lab-inject", ["data", "lab-inject", "{O}/lab", "--seed", "7"], (0,)),
    ("data lab-round", ["data", "lab-round", "{O}/lab2", "--seed", "7"], (0,)),
    # mapping, migration, inventory
    ("map scaffold", ["map", "scaffold", "{M}/xml/PR_001.xml", "--out", "{O}/map.csv"], (0,)),
    ("map apply", ["map", "apply", "{O}/map.csv", "{M}/xml/PR_002.xml", "--out", "{O}/mapped"], (0, 1)),
    ("map coverage", ["map", "coverage", "{O}/map.csv", "{M}/xml"], (0, 1)),
    ("migrate plan", ["migrate", "plan"], (0,)),
    ("inventory import", ["inventory", "import", "{W}/samples/likely_active_docs.csv", "--out", "{O}/inventory.csv"], (0,)),
    # CCM lab
    ("author compile", ["author", "compile", "{R}/examples/ccm/CLAIM_ACK.txt", "{O}/CLAIM_ACK.xml"], (0,)),
    ("design lint", ["design", "lint", "{R}/examples/ccm/CLAIM_ACK.xml"], (0,)),
    ("design inspect", ["design", "inspect", "{R}/examples/ccm/CLAIM_ACK.xml"], (0,)),
    ("design preview", ["design", "preview", "{R}/examples/ccm/CLAIM_ACK.xml", "{R}/examples/ccm/records/C1001.xml"], (0,)),
    ("compose", ["compose", "{R}/examples/ccm/CLAIM_ACK.xml", "{R}/examples/ccm/records", "--out", "{O}/composed"], (0, 1)),
    ("respond new", ["respond", "new", "{R}/examples/ccm/CLAIM_ACK.xml", "{R}/examples/ccm/records/C1001.xml", "--store", "{O}/cases"], (0,)),
    # tracker, matrix, defects
    ("tracker init", ["tracker", "init", "{O}/tracker", "--templates", "T001-T003"], (0,)),
    ("tracker status", ["tracker", "status", "{O}/tracker", "--report", "{O}/compare/parity.json", "--out", "{O}/tracker-status"], (0, 1)),
    ("defects check", ["defects", "check", "{W}/tracker"], (0, 1)),
    ("matrix add", ["matrix", "add", "--template", "T001", "--workflow", "batch", "--scenario", "policy-print", "--environment", "DEV"], (0,)),
    ("matrix list", ["matrix", "list"], (0,)),
    ("matrix check", ["matrix", "check"], (0, 1)),
    ("matrix coverage", ["matrix", "coverage"], (0,)),
    # audit
    ("audit plan", ["audit", "plan", "{R}/examples/audit/demo.toml"], (0,)),
    ("audit run A", ["audit", "run", "{R}/examples/audit/demo.toml", "--out", "{O}/audit-a", "--quiet"], (0, 1)),
    ("audit run B", ["audit", "run", "{R}/examples/audit/demo.toml", "--out", "{O}/audit-b", "--quiet"], (0, 1)),
    ("audit diff", ["audit", "diff", "{O}/audit-a/report.json", "{O}/audit-b/report.json"], (0, 1)),
    ("audit demo", ["audit", "demo"], (0, 1)),
    # operations
    ("ops logscan (liberty)", ["ops", "logscan", "{M}/logs/liberty"], (1,)),
    ("ops logscan (post-batch)", ["ops", "logscan", "{M}/logs/postbatch"], (1,)),
    ("watch scan (logs + intake)", ["watch", "scan", "{M}/logs", "{M}/xml", "{M}/xml-broken"], (1,)),
    ("watch scan (job timings)", ["watch", "scan", "{M}/logs/jobs", "{M}/jobhistory", "--kind", "jobs"], (0,)),
    ("ops reconcile", ["ops", "reconcile", "--input", "{M}/pfish/input", "--archive", "{M}/pfish/archive", "--output", "{M}/pfish/output", "--all"], (1,)),
    ("timings jobs (logs)", ["timings", "jobs", "{M}/logs/jobs", "--source", "logs", "--out", "{O}/timings-logs"], (0,)),
    ("timings jobs (csv)", ["timings", "jobs", "{M}/jobhistory/prod46_jobhistory.csv", "--source", "csv", "--job-col", "JOB_ID", "--doc-col", "DOCUMENT_ID", "--template-col", "TEMPLATE", "--start-col", "START_TIME", "--end-col", "END_TIME", "--out", "{O}/timings-csv"], (0,)),
    ("timings compare", ["timings", "compare", "{M}/logs/jobs", "--source", "logs", "--slow", "J200", "--fast", "J100", "--deploys", "{M}/deploys.csv", "--out", "{O}/timings-compare"], (0, 1)),
    # journal, dashboards, Jira, gates
    ("jira summary", ["jira", "summary", "{M}/jira/core_technology_mock.csv"], (0,)),
    ("log", ["log", "--kind", "note", "smoke test entry"], (0,)),
    ("snapshot", ["snapshot"], (0,)),
    ("standup", ["standup"], (0,)),
    ("today", ["today", "--ascii", "--no-color"], (0,)),
    ("dash", ["dash", "--ascii", "--no-color"], (0,)),
    ("gate", ["gate", "--count", "6", "--out", "{O}/gate"], (0, 1)),
    ("flow list", ["flow", "list"], (0,)),
    ("flow case (dry run)", ["flow", "--dry-run", "case", "TEMPLATE=T001", "WORKFLOW=batch", "SCENARIO=policy-print"], (0,)),
    ("tools list", ["tools", "list"], (0,)),
    ("tools run xml-peek", ["tools", "run", "xml-peek", "{M}/xml-batch/Policy_Print_batch.xml", "--count", "2"], (0,)),
    ("sync pack", ["sync", "pack", "--out", "{O}/sync.zip"], (0,)),
    ("sync verify", ["sync", "verify", "{O}/sync.zip"], (0,)),
    ("sync plan", ["sync", "plan", "{O}/sync.zip", "{O}/sync-dest"], (0, 1)),
]


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    mock, out = Path(argv[0]).expanduser().resolve(), Path(argv[1]).expanduser().resolve()
    only = argv[argv.index("--only") + 1] if "--only" in argv else None
    if not (mock / "xml").is_dir():
        print(f"{mock} is not a make-mock folder: run  dgh tools run make-mock {mock}")
        return 2
    if out.exists():
        print(f"{out} exists; give a new folder (every run writes a fresh one)")
        return 2
    (out / "logs").mkdir(parents=True)
    ws = out / "ws"
    shutil.copytree(REPO / "engagements" / "aaalife", ws, ignore=shutil.ignore_patterns("corpus", "reports"))
    env = dict(os.environ, PYTHONPATH=str(REPO) + os.pathsep + os.environ.get("PYTHONPATH", ""), DGH_WORKSPACE=str(ws), DGH_MASK_SALT="mock-salt-123", PYTHONIOENCODING="utf-8")
    sub = {"{M}": str(mock), "{O}": str(out), "{R}": str(REPO), "{W}": str(ws)}
    rows, broken = [], 0
    for name, args, ok in STEPS:
        if only and only not in name:
            continue
        cmd = [sys.executable, "-m", "docgenhandler"] + [_sub(a, sub) for a in args]
        p = subprocess.run(cmd, cwd=str(out), env=env, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=600)
        text = p.stdout + p.stderr
        tb = "Traceback (most recent call last)" in text or "No module named" in text
        verdict = "BROKEN" if (p.returncode >= 2 or tb) else ("ok" if p.returncode in ok else "CHECK")
        if verdict == "BROKEN" and not tb and ("no word positions" in text or "PDF compare needs Poppler" in text):
            verdict = "SKIP"   # optional PDF reader missing on this machine: pip install pypdf (or add Poppler to PATH)
        broken += verdict not in ("ok", "SKIP")
        first = next((ln.strip() for ln in text.splitlines()[::-1] if ln.strip() and
                      (verdict == "ok" or "rror" in ln or "dgh:" in ln)), "")[:140]
        (out / "logs" / (name.replace(" ", "_").replace("(", "").replace(")", "").replace(",", "") + ".txt")).write_text(
            "$ dgh " + " ".join(cmd[3:]) + f"\nexit {p.returncode}\n\n" + text, encoding="utf-8")
        rows.append({"step": name, "exit": p.returncode, "expected": "/".join(map(str, ok)), "verdict": verdict,
                     "detail": "" if verdict == "ok" else first})
        hint = "pip install pypdf, or add Poppler to PATH" if verdict == "SKIP" else first
        print(f"{verdict:<7} {p.returncode}  {name:<28} {'' if verdict == 'ok' else hint}")
    with (out / "smoke.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    print(f"\n{len(rows) - broken} of {len(rows)} steps ok or skipped; details in {out / 'smoke.csv'} and {out / 'logs'}")
    return 1 if broken else 0


def _sub(a: str, sub: dict) -> str:
    for k, v in sub.items():
        a = a.replace(k, v)
    return a


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
