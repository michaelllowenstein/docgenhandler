"""Jira CSV exports: normalize, summarize, and find the structural risks a burndown hides.

Accepts both export shapes seen on this engagement:
  Key,Issue Type,Parent,Summary,Status,Assignee,Start date,...,Due date,...
  key,summary,status,type,assignee,parent,due,priority,team,components,created,updated,epic_name
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from collections import Counter, defaultdict
from pathlib import Path

ALIASES = {
    "key": "key", "issue key": "key", "summary": "summary", "status": "status",
    "issue type": "type", "type": "type", "assignee": "assignee", "parent": "parent",
    "due date": "due", "due": "due", "inferred due date": "due_inferred", "priority": "priority",
    "created": "created", "updated": "updated", "epic_name": "epic", "components": "components",
}
DONE = {"done", "closed", "resolved", "dropped", "cancelled", "won't do", "wont do"}
ACTIVE = {"in progress", "in review", "review", "ready to deploy", "testing"}


def _date(v: str) -> dt.date | None:
    v = (v or "").strip()
    if not v:
        return None
    for fmt in ("%d/%b/%y %I:%M %p", "%d/%b/%y", "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return dt.datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    return None


def read(paths: list[Path]) -> list[dict]:
    """Merge exports; the later file wins for a key that appears twice."""
    by_key: dict[str, dict] = {}
    for p in paths:
        with Path(p).open(encoding="utf-8-sig", newline="") as fh:
            for raw in csv.DictReader(fh):
                row = {}
                for k, v in raw.items():
                    if k is None:
                        continue
                    name = ALIASES.get(k.strip().lower())
                    if name and (v or "").strip():
                        row.setdefault(name, v.strip())
                if not row.get("key"):
                    continue
                row.setdefault("status", "")
                row.setdefault("type", "")
                row.setdefault("assignee", "")
                row.setdefault("parent", "")
                row["source"] = Path(p).name
                by_key[row["key"]] = {**by_key.get(row["key"], {}), **row}
    return list(by_key.values())


def is_done(row: dict) -> bool:
    return row.get("status", "").strip().lower() in DONE


def bucket(row: dict) -> str:
    s = row.get("status", "").strip().lower()
    if s in DONE:
        return "done"
    if s in ACTIVE:
        return "active"
    return "open"


def _key_num(k: str) -> tuple:
    m = re.match(r"([A-Z]+)-(\d+)", k)
    return (m.group(1), int(m.group(2))) if m else (k, 0)


def summarize(rows: list[dict], today: dt.date | None = None, watch: list[str] | None = None) -> dict:
    today = today or dt.date.today()
    unresolved = [r for r in rows if not is_done(r)]
    defects = [r for r in unresolved if r.get("type", "").lower() in ("defect", "bug")]
    unassigned = [r for r in unresolved if r.get("assignee", "").lower() in ("", "unassigned")
                  and r.get("type", "").lower() not in ("epic",)]
    overdue = []
    for r in unresolved:
        d = _date(r.get("due", "")) or _date(r.get("due_inferred", ""))
        if d and d < today:
            overdue.append({**r, "days_overdue": (today - d).days})
    clusters: dict[str, list[str]] = defaultdict(list)
    for r in defects:
        clusters[r.get("parent", "") or "(no parent)"].append(r["key"])
    load = Counter(r.get("assignee") or "Unassigned" for r in unresolved)
    return {
        "today": today.isoformat(), "issues": len(rows),
        "by_status": dict(Counter(r.get("status") or "(none)" for r in rows).most_common()),
        "by_bucket": dict(Counter(bucket(r) for r in rows)),
        "by_type": dict(Counter(r.get("type") or "(none)" for r in rows).most_common()),
        "open_defects": len(defects),
        "defect_clusters": {p: sorted(k, key=_key_num) for p, k in sorted(clusters.items(), key=lambda x: -len(x[1]))},
        "unassigned_open": sorted((r["key"] for r in unassigned), key=_key_num),
        "overdue": sorted(({"key": r["key"], "days": r["days_overdue"], "summary": r.get("summary", "")}
                           for r in overdue), key=lambda x: -x["days"]),
        "assignee_load": dict(load.most_common()),
        "watch": {k: next(({"status": r.get("status"), "assignee": r.get("assignee") or "Unassigned",
                            "summary": r.get("summary", "")} for r in rows if r["key"] == k), None)
                  for k in (watch or [])},
    }


def gates(rows: list[dict], gate_list) -> list[dict]:
    idx = {r["key"]: r for r in rows}
    out = []
    for g in gate_list:
        r = idx.get(g.key)
        st = (r or {}).get("status", "not in export")
        out.append({"order": g.order, "key": g.key, "title": g.title, "status": st,
                    "assignee": (r or {}).get("assignee", "") or "Unassigned",
                    "done": bool(r and is_done(r)),
                    "blocked_by": [d for d in g.depends if d in idx and not is_done(idx[d])]})
    return out


def markdown(s: dict, gate_rows: list[dict] | None = None) -> str:
    lines = [f"# Jira summary {s['today']}", "",
             f"{s['issues']} issues: " + ", ".join(f"{v} {k}" for k, v in s["by_bucket"].items())
             + f". {s['open_defects']} unresolved defects.", ""]
    if gate_rows:
        lines += ["## Gates in order", "", "| # | Key | Gate | Status | Owner | Blocked by |", "| --- | --- | --- | --- | --- | --- |"]
        lines += [f"| {g['order']} | {g['key']} | {g['title']} | {g['status']} | {g['assignee']} | "
                  f"{', '.join(g['blocked_by'])} |" for g in gate_rows]
        lines.append("")
    if s["unassigned_open"]:
        lines += ["## Unassigned and unresolved", "", ", ".join(s["unassigned_open"]), ""]
    if s["overdue"]:
        lines += ["## Overdue", ""] + [f"- {o['key']} ({o['days']} days): {o['summary']}" for o in s["overdue"]] + [""]
    lines += ["## Defect clusters by parent (one root investigation per cluster?)", ""]
    lines += [f"- {p}: {', '.join(k)}" for p, k in s["defect_clusters"].items()] or ["- none"]
    if s.get("watch"):
        lines += ["", "## Watch list", ""]
        for k, v in s["watch"].items():
            lines.append(f"- {k}: " + (f"{v['status']}, {v['assignee']}, {v['summary']}" if v else "not in export"))
    return "\n".join(lines) + "\n"
