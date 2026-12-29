"""Migration path generation: from the repository document list to a dated, per-template plan.

Input is the repository document list (for example likely_active_docs.csv, the
DOCUMENT_ID/NAME/CATEGORY_NAME/NEEDS_COMPILE/NEEDS_MIGRATION export). The inventory
classifier decides which rows are production documents and which are backups, tests or
variants; this module turns that into:

  * an action per family: migrate+compile, migrate, compile, verify, confirm-scope, retire-candidate
  * a priority score (batch-critical category, NY/regulatory, family size, pending flags)
  * a wave and planned date, filling business days up to the deadline at a stated capacity
  * the stage path every template walks (S1 baseline .. S8 TEST promotion), with the current
    stage taken from the validation matrix and tracker when they mention the template

The classification is a heuristic. Every row carries the rule that decided it so a reviewer
can overrule it in the CSV; treat the plan as the starting point for the scope conversation.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
import re
from collections import Counter
from pathlib import Path

from . import inventory

STAGES = [
    ("S1", "baseline", "Saved 4.6 SP1 output or team-approved expected output is on file"),
    ("S2", "preflight", "Input fixtures pass dgh pf validate (parser, XSD, fields, rules)"),
    ("S3", "migrate", "Migrated/compiled in DEV Designer, version recorded"),
    ("S4", "render", "Rendered on 23.4 DEV (interactive preview and/or batch job)"),
    ("S5", "compare", "Compared with the baseline (dgh compare / dgh pf verify)"),
    ("S6", "triage", "Differences triaged: defect logged, fixed and retested, or approved difference"),
    ("S7", "signoff", "Reviewer sign-off recorded in the matrix"),
    ("S8", "promote", "Promoted to TEST and smoke-checked"),
]
STAGE_INDEX = {s[1]: i for i, s in enumerate(STAGES)}
BATCH_CATEGORIES = re.compile(r"(?i)policy|print|batch|annual|statement|corr|claim|bill")


def action_for(fam: dict) -> tuple[str, str]:
    if not fam["production"]:
        return "confirm-scope", "no production-looking document in this family"
    mig = fam["flags"].get("needs_migration", 0)
    comp = fam["flags"].get("needs_compile", 0)
    prod = fam["production"][0]
    mig_p = prod.get("needs_migration") == "1"
    comp_p = prod.get("needs_compile") == "1"
    if mig_p and comp_p:
        return "migrate+compile", "production doc flags NEEDS_MIGRATION=1 and NEEDS_COMPILE=1"
    if mig_p:
        return "migrate", "production doc flags NEEDS_MIGRATION=1"
    if comp_p:
        return "compile", "production doc flags NEEDS_COMPILE=1"
    if mig or comp:
        return "verify", "production doc clean; copies in the family still carry flags"
    return "verify", "no pending flags; verify output parity only"


def priority(fam: dict) -> int:
    score = 0
    cats = " ".join(sorted(c for c in fam["categories"] if c))
    if BATCH_CATEGORIES.search(cats) or BATCH_CATEGORIES.search(fam["family"]):
        score += 3
    if "NY" in fam["jurisdiction"]:
        score += 2
    size = sum(len(fam[r]) for r in ("production", "variant", "backup", "test"))
    score += min(size, 5)
    if fam["production"] and fam["production"][0].get("needs_migration") == "1":
        score += 2
    return score


def business_days(start: dt.date, end: dt.date) -> list[dt.date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += dt.timedelta(days=1)
    return out


def _stage_from(template_id: str, names: set[str], matrix: list[dict], tracker_rows: list[dict]) -> str:
    keys = {template_id.casefold(), *(n.casefold() for n in names)}
    m = [r for r in matrix if (r.get("template_id") or "").casefold() in keys]
    t = [r for r in tracker_rows if (r.get("template_id") or "").casefold() in keys]
    if m:
        st = {r.get("status", "").upper() for r in m}
        if st and st <= {"PASS", "APPROVED_DIFFERENCE"}:
            return "signoff"
        if "FAIL" in st:
            return "triage"
        if "PASS" in st:
            return "compare"
        return "preflight"
    if t:
        s = t[0].get("state", "")
        return {"signed_off": "signoff", "passed": "compare", "retest": "triage", "defect_open": "triage",
                "needs_triage": "triage", "error": "render"}.get(s, "baseline")
    return "baseline"


def plan(doclist: Path, deadline: dt.date, capacity_per_day: float = 0, today: dt.date | None = None,
         rules: dict | None = None, matrix: list[dict] | None = None, tracker_rows: list[dict] | None = None,
         reserve_days: int = 3) -> dict:
    """Build the plan. reserve_days are held back before the deadline for TEST, UAT and cutover."""
    today = today or dt.date.today()
    prof = inventory.load_profile(rules)
    result = inventory.analyze(inventory.read_rows(doclist), prof)
    fams = sorted(result["families"].values(), key=lambda f: (-priority(f), f["family"].casefold()))
    work_days = business_days(today, deadline)
    usable = work_days[:-reserve_days] if len(work_days) > reserve_days else work_days[:1]
    in_scope = [f for f in fams if action_for(f)[0] not in ("confirm-scope",)]
    need = len(in_scope)
    if not capacity_per_day:
        capacity_per_day = math.ceil(need / max(len(usable), 1)) if need else 1
    rows = []
    slot = 0
    for f in fams:
        act, why = action_for(f)
        names = {d["name"] for r in ("production", "variant") for d in f[r]}
        stage = _stage_from(f["template_id"], names, matrix or [], tracker_rows or [])
        if act == "confirm-scope":
            planned, wave = "", "scope"
        else:
            idx = min(int(slot // capacity_per_day), len(usable) - 1) if usable else 0
            day = usable[idx] if usable else today
            planned = day.isoformat()
            wave = f"W{idx // 5 + 1}"
            slot += 1
        prod = f["production"][0] if f["production"] else {}
        rows.append({
            "template_id": f["template_id"], "family": f["family"],
            "category": ";".join(sorted(c for c in f["categories"] if c)),
            "production_doc_id": prod.get("document_id", ""), "production_name": prod.get("name", ""),
            "action": act, "action_reason": why, "priority": priority(f), "wave": wave,
            "planned_date": planned, "current_stage": stage,
            "next_stage": STAGES[min(STAGE_INDEX[stage] + 1, len(STAGES) - 1)][1],
            "copies": len(f["variant"]) + len(f["backup"]) + len(f["test"]),
            "retire_candidates": ";".join(d["document_id"] for d in f["backup"] + f["test"]),
            "jurisdiction": ";".join(sorted(f["jurisdiction"])),
            "change_refs": ";".join(sorted(f["change_refs"])),
        })
    acts = Counter(r["action"] for r in rows)
    stages = Counter(r["current_stage"] for r in rows if r["action"] != "confirm-scope")
    retire = sum(len(f["backup"]) + len(f["test"]) for f in fams)
    summary = {
        "today": today.isoformat(), "deadline": deadline.isoformat(),
        "business_days_left": len(work_days), "reserve_days": reserve_days, "working_days_for_templates": len(usable),
        "families": len(fams), "in_scope": need, "actions": dict(acts), "stages": dict(stages),
        "retire_candidates": retire, "capacity_per_day": capacity_per_day,
        "required_per_day": round(need / max(len(usable), 1), 2),
        "at_risk": need > capacity_per_day * len(usable),
        "doc_summary": result["summary"],
    }
    return {"rows": rows, "summary": summary}


def write(plan_: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    rows = plan_["rows"]
    with (out / "migration_path.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["template_id"])
        w.writeheader()
        w.writerows(rows)
    (out / "migration_path.md").write_text(markdown(plan_), encoding="utf-8")


def markdown(plan_: dict) -> str:
    s = plan_["summary"]
    rows = plan_["rows"]
    lines = [f"# Migration path, generated {s['today']}", "",
             f"{s['in_scope']} families in scope across {s['working_days_for_templates']} working days "
             f"(deadline {s['deadline']}, {s['reserve_days']} business days held back for TEST, UAT and cutover). "
             f"Required pace {s['required_per_day']} per day; planned capacity {s['capacity_per_day']} per day"
             + (" **(at risk)**." if s["at_risk"] else "."), "",
             f"{s['retire_candidates']} backup or test copies are retire candidates; confirm before excluding them.", "",
             "## Actions", "", "| Action | Families |", "| --- | --- |"]
    lines += [f"| {a} | {n} |" for a, n in sorted(s["actions"].items())]
    lines += ["", "## Stage path every template walks", "", "| Stage | Name | Done when |", "| --- | --- | --- |"]
    lines += [f"| {c} | {n} | {d} |" for c, n, d in STAGES]
    lines += ["", "## Current stage (in-scope families)", "", "| Stage | Families |", "| --- | --- |"]
    lines += [f"| {n} | {s['stages'].get(n, 0)} |" for _, n, _ in STAGES]
    lines += ["", "## First 25 by priority", "",
              "| Planned | Wave | Template | Action | Stage | Category | Priority |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for r in [r for r in rows if r["action"] != "confirm-scope"][:25]:
        lines.append(f"| {r['planned_date']} | {r['wave']} | {r['production_name'] or r['family']} | {r['action']} | "
                     f"{r['current_stage']} | {r['category']} | {r['priority']} |")
    scope = [r for r in rows if r["action"] == "confirm-scope"]
    if scope:
        lines += ["", f"## Confirm scope ({len(scope)} families with no production-looking document)", ""]
        lines += [f"- {r['family']} ({r['copies']} copies)" for r in scope[:40]]
    q = s["doc_summary"].get("quality", [])
    if q:
        lines += ["", "## Data quality notes from the document list", ""] + [f"- {x}" for x in q]
    return "\n".join(lines) + "\n"
