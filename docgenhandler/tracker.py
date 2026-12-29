"""100-template batch tracking: inventory + parity reports + defect register.

Files (CSV, UTF-8, edited by hand or in Excel; a BOM is accepted):
  inventory.csv  template_id,name,family,data_sources,channels,owner,priority,signoff,notes
  defects.csv    id,templates,root_cause,severity,status,found_in,observed,expected,
                 remediation,evidence,fix_ref,opened,closed
`templates` accepts lists and ranges: "T001-T005;T010".
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
from collections import Counter
from pathlib import Path

ROOT_CAUSES = {
    "field_mapping", "namespace_drift", "rounding_precision", "encoding_locale",
    "conditional_logic", "malformed_xpath", "font_layout", "pagination",
    "data_source", "environment", "compile_failure", "expected_change", "other",
}
SEVERITIES = {"critical", "high", "medium", "low"}
DEFECT_OPEN = {"open", "in_progress", "fixed"}         # fixed = awaiting retest
DEFECT_DONE = {"verified", "closed", "wont_fix", "accepted"}
INVENTORY_COLS = ["template_id", "name", "family", "data_sources", "channels", "owner", "priority",
                  "signoff", "notes"]
DEFECT_COLS = ["id", "templates", "root_cause", "severity", "status", "found_in", "observed", "expected",
               "remediation", "evidence", "fix_ref", "opened", "closed"]

STATES = ["not_run", "needs_triage", "defect_open", "retest", "passed", "signed_off", "error"]


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return [{k.strip(): (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(fh)]


def write_csv(path: Path, rows: list[dict], cols: list[str]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


_RANGE = re.compile(r"^([A-Za-z]*-?)(\d+)\s*-\s*\1?(\d+)$")


def expand(spec: str) -> list[str]:
    out: list[str] = []
    for part in re.split(r"[;,\s]+", spec.strip()):
        if not part:
            continue
        m = _RANGE.match(part)
        if m:
            prefix, lo, hi = m.group(1), m.group(2), m.group(3)
            width = len(lo)
            out += [f"{prefix}{n:0{width}d}" for n in range(int(lo), int(hi) + 1)]
        else:
            out.append(part)
    return out


def check_defects(defects: list[dict], inventory_ids: set[str] | None) -> list[str]:
    problems, seen = [], set()
    for d in defects:
        did = d.get("id", "")
        if not did:
            problems.append("row without id")
            continue
        if did in seen:
            problems.append(f"{did}: duplicate id")
        seen.add(did)
        if d.get("root_cause") not in ROOT_CAUSES:
            problems.append(f"{did}: root_cause '{d.get('root_cause')}' not in {sorted(ROOT_CAUSES)}")
        if d.get("severity") not in SEVERITIES:
            problems.append(f"{did}: severity '{d.get('severity')}' not in {sorted(SEVERITIES)}")
        if d.get("status") not in DEFECT_OPEN | DEFECT_DONE:
            problems.append(f"{did}: status '{d.get('status')}' unknown")
        ids = expand(d.get("templates", ""))
        if not ids:
            problems.append(f"{did}: no templates")
        if inventory_ids is not None:
            unknown = [t for t in ids if t not in inventory_ids]
            if unknown:
                problems.append(f"{did}: templates not in inventory: {', '.join(unknown[:5])}")
        if d.get("status") in DEFECT_DONE and not d.get("closed"):
            problems.append(f"{did}: closed status without closed date")
        if d.get("status") in ("fixed", "verified") and not d.get("fix_ref"):
            problems.append(f"{did}: fixed without fix_ref (commit or change ticket)")
    return problems


def latest_results(reports: list[Path]) -> dict[str, dict]:
    """Per template, the result from the newest report that covers it."""
    loaded = []
    for p in reports:
        data = json.loads(p.read_text(encoding="utf-8"))
        if data.get("schema") != "docgenplus.parity/2":
            raise ValueError(f"{p}: not a docgenplus.parity/2 report")
        loaded.append((data["generated"], p, data))
    results: dict[str, dict] = {}
    for generated, path, data in sorted(loaded, key=lambda x: x[0]):
        for tid, t in data["templates"].items():
            results[tid] = {**t, "report": str(path), "generated": generated}
    return results


def status(inventory: list[dict], defects: list[dict], results: dict[str, dict]) -> list[dict]:
    open_by_t: dict[str, list[str]] = {}
    for d in defects:
        if d.get("status") in DEFECT_OPEN:
            for t in expand(d.get("templates", "")):
                open_by_t.setdefault(t, []).append(d["id"])
    rows = []
    for item in inventory:
        tid = item["template_id"]
        r = results.get(tid)
        linked = open_by_t.get(tid, [])
        if r is None:
            state = "not_run"
        elif r["errors"]:
            state = "error"
        elif r["failing"] == 0:
            state = "retest" if linked else ("signed_off" if item.get("signoff") else "passed")
        else:
            state = "defect_open" if linked else "needs_triage"
        rows.append({
            "template_id": tid, "name": item.get("name", ""), "family": item.get("family", ""),
            "owner": item.get("owner", ""), "state": state,
            "documents": r["documents"] if r else "", "failing": r["failing"] if r else "",
            "issues": ";".join(f"{k}={v}" for k, v in sorted(r["issues"].items())) if r else "",
            "open_defects": ";".join(linked), "last_run": r["generated"] if r else "",
        })
    return rows


def summary_md(rows: list[dict], defects: list[dict], today: str) -> str:
    counts = Counter(r["state"] for r in rows)
    total = len(rows)
    done = counts["passed"] + counts["signed_off"]
    lines = [f"# Template status {today}", "",
             f"{done} of {total} templates pass ({counts['signed_off']} signed off). "
             f"{counts['needs_triage']} need triage, {counts['defect_open']} have open defects, "
             f"{counts['retest']} await defect closure, {counts['error']} errored, {counts['not_run']} not run.", "",
             "| State | Templates |", "| --- | --- |"]
    lines += [f"| {s} | {counts[s]} |" for s in STATES]
    open_defects = [d for d in defects if d.get("status") in DEFECT_OPEN]
    by_cause = Counter(d.get("root_cause", "") for d in open_defects)
    lines += ["", "## Open defects by root cause", "", "| Root cause | Open defects |", "| --- | --- |"]
    lines += [f"| {c} | {n} |" for c, n in by_cause.most_common()] or ["| none | 0 |"]
    queue = [r for r in rows if r["state"] in ("needs_triage", "error")]
    if queue:
        lines += ["", "## Triage queue", "", "| Template | State | Issues |", "| --- | --- | --- |"]
        lines += [f"| {r['template_id']} | {r['state']} | {r['issues']} |" for r in queue]
    retest = [r for r in rows if r["state"] == "retest"]
    if retest:
        lines += ["", "## Passing with open defects (verify and close)", ""]
        lines += [f"- {r['template_id']}: {r['open_defects']}" for r in retest]
    return "\n".join(lines) + "\n"


def run_status(workdir: Path, reports: list[Path], out: Path) -> dict:
    inventory = read_csv(workdir / "inventory.csv")
    defects_path = workdir / "defects.csv"
    defects = read_csv(defects_path) if defects_path.exists() else []
    problems = check_defects(defects, {i["template_id"] for i in inventory})
    rows = status(inventory, defects, latest_results(reports))
    today = dt.date.today().isoformat()
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "status.csv", rows, list(rows[0].keys()) if rows else ["template_id"])
    (out / "status.md").write_text(summary_md(rows, defects, today), encoding="utf-8")
    counts = Counter(r["state"] for r in rows)
    history = out / "history.csv"
    new = not history.exists()
    with history.open("a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["date", *STATES])
        w.writerow([today, *[counts[s] for s in STATES]])
    return {"counts": dict(counts), "defect_problems": problems}


def init(workdir: Path, template_ids: list[str]) -> None:
    workdir.mkdir(parents=True, exist_ok=True)
    inv = workdir / "inventory.csv"
    if inv.exists():
        raise FileExistsError(inv)
    write_csv(inv, [{"template_id": t} for t in template_ids], INVENTORY_COLS)
    dp = workdir / "defects.csv"
    if not dp.exists():
        write_csv(dp, [], DEFECT_COLS)
