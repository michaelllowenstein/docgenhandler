"""Daily progress: an append-only work journal plus one metrics snapshot per day.

journal/events.jsonl   one JSON object per line: ts, date, kind, text, refs, actor, host
journal/snapshots.csv  one row per day (re-running a snapshot replaces that day's row)

Both files are plain text and merge cleanly between the laptop, jumpbox and CloudPC
(append-only lines; the snapshot CSV is keyed by date). Commands that change evidence
(compare, matrix updates, pre-flight runs) add a `run` event automatically.
"""
from __future__ import annotations

import csv
import datetime as dt
import getpass
import json
import os
import platform
from collections import Counter
from pathlib import Path

from . import jira as jira_mod, matrix, tracker
from .workspace import Workspace

KINDS = ["note", "run", "fix", "defect", "blocker", "decision", "meeting", "access"]
SNAP_COLS = ["date", "days_left", "business_days_left", "target",
             "templates_passed", "templates_failed", "templates_blocked", "templates_pending", "templates_touched",
             "cases", "cases_pass", "cases_fail", "cases_blocked", "cases_pending", "cases_approved_diff",
             "defects_open", "defects_open_high", "defects_closed",
             "jira_issues", "jira_open", "jira_active", "jira_done", "jira_open_defects", "jira_unassigned",
             "jira_overdue", "events"]


def _journal(ws: Workspace) -> Path:
    d = ws.paths.get("journal") or (ws.root / "journal")
    d.mkdir(parents=True, exist_ok=True)
    return d


def log(ws: Workspace, text: str, kind: str = "note", refs: list[str] | None = None, when: dt.datetime | None = None) -> dict:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {KINDS}")
    ts = (when or dt.datetime.now()).astimezone()
    ev = {"ts": ts.isoformat(timespec="seconds"), "date": ts.date().isoformat(), "kind": kind, "text": text,
          "refs": refs or [], "actor": getpass.getuser(), "host": platform.node()}
    with (_journal(ws) / "events.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(ev, ensure_ascii=False) + "\n")
    return ev


def try_log(ws: Workspace | None, text: str, kind: str = "run", refs: list[str] | None = None) -> None:
    """Best effort; never let journaling break a command. DGH_NO_JOURNAL=1 turns it off."""
    if ws is None or os.environ.get("DGH_NO_JOURNAL"):
        return
    try:
        if (ws.root / "workspace.toml").is_file():
            log(ws, text, kind, refs)
    except OSError:
        pass


def events(ws: Workspace, since: dt.date | None = None, until: dt.date | None = None) -> list[dict]:
    f = _journal(ws) / "events.jsonl"
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        d = dt.date.fromisoformat(ev["date"])
        if (since and d < since) or (until and d > until):
            continue
        out.append(ev)
    return sorted(out, key=lambda e: e["ts"])


def client_defects(ws: Workspace) -> list[dict]:
    p = (ws.path("tracker") or ws.root / "tracker") / "defects.csv"
    if not p.exists():
        return []
    return [d for d in tracker.read_csv(p) if d.get("found_in", "").lower() != "rehearsal"]


def measure(ws: Workspace, today: dt.date | None = None) -> dict:
    today = today or dt.date.today()
    m = {c: 0 for c in SNAP_COLS}
    m["date"] = today.isoformat()
    m["days_left"] = ws.days_left(today) if ws.deadline else ""
    m["business_days_left"] = ws.business_days_left(today) if ws.deadline else ""
    m["target"] = ws.target_templates
    mx = ws.path("matrix")
    rows = matrix.read(mx) if mx else []
    cov = matrix.coverage(rows, ws.target_templates)
    m.update(templates_passed=cov["templates_by_state"]["PASS"], templates_failed=cov["templates_by_state"]["FAIL"],
             templates_blocked=cov["templates_by_state"]["BLOCKED"], templates_pending=cov["templates_by_state"]["PENDING"],
             templates_touched=cov["templates_touched"], cases=cov["cases"],
             cases_pass=cov["by_status"]["PASS"], cases_fail=cov["by_status"]["FAIL"],
             cases_blocked=cov["by_status"]["BLOCKED"], cases_pending=cov["by_status"]["PENDING"],
             cases_approved_diff=cov["by_status"]["APPROVED_DIFFERENCE"])
    defects = client_defects(ws)
    open_d = [d for d in defects if d.get("status") in tracker.DEFECT_OPEN]
    m["defects_open"] = len(open_d)
    m["defects_open_high"] = sum(1 for d in open_d if d.get("severity") in ("critical", "high"))
    m["defects_closed"] = sum(1 for d in defects if d.get("status") in tracker.DEFECT_DONE)
    jrows = jira_mod.read([p for p in ws.jira if p.exists()]) if ws.jira else []
    if jrows:
        s = jira_mod.summarize(jrows, today)
        m.update(jira_issues=s["issues"], jira_open=s["by_bucket"].get("open", 0),
                 jira_active=s["by_bucket"].get("active", 0), jira_done=s["by_bucket"].get("done", 0),
                 jira_open_defects=s["open_defects"], jira_unassigned=len(s["unassigned_open"]),
                 jira_overdue=len(s["overdue"]))
    m["events"] = len(events(ws, today, today))
    return m


def snapshots(ws: Workspace) -> list[dict]:
    f = _journal(ws) / "snapshots.csv"
    if not f.exists():
        return []
    with f.open(encoding="utf-8", newline="") as fh:
        return sorted(csv.DictReader(fh), key=lambda r: r["date"])


def snapshot(ws: Workspace, today: dt.date | None = None) -> dict:
    m = measure(ws, today)
    rows = [r for r in snapshots(ws) if r["date"] != m["date"]] + [{k: str(v) for k, v in m.items()}]
    rows.sort(key=lambda r: r["date"])
    f = _journal(ws) / "snapshots.csv"
    tmp = f.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=SNAP_COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(f)
    return m


def _int(v) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def delta(ws: Workspace, today: dt.date | None = None) -> dict:
    """Today's measurements against the most recent earlier snapshot."""
    today = today or dt.date.today()
    now = measure(ws, today)
    prev = [r for r in snapshots(ws) if r["date"] < today.isoformat()]
    base = prev[-1] if prev else None
    d = {}
    for k in SNAP_COLS[3:]:
        d[k] = _int(now[k]) - (_int(base[k]) if base else 0)
    return {"since": base["date"] if base else None, "now": now, "delta": d}


def standup(ws: Workspace, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    dd = delta(ws, today)
    since = dt.date.fromisoformat(dd["since"]) + dt.timedelta(days=1) if dd["since"] else today - dt.timedelta(days=1)
    evs = events(ws, since, today)
    by_kind: dict[str, list[dict]] = {}
    for e in evs:
        by_kind.setdefault(e["kind"], []).append(e)
    n, d = dd["now"], dd["delta"]

    def sign(v):
        return f"+{v}" if v > 0 else str(v)
    lines = [f"# Standup {today.isoformat()} ({ws.name})", ""]
    if ws.deadline:
        lines.append(f"{n['days_left']} calendar days ({n['business_days_left']} business days) to {ws.deadline.isoformat()}.")
    lines += ["", "## Progress since " + (dd["since"] or "start"), "",
              f"- Templates passing: {n['templates_passed']} of {n['target'] or n['templates_touched']} ({sign(d['templates_passed'])})",
              f"- Cases run: {n['cases'] - n['cases_pending']} of {n['cases']} recorded; "
              f"{n['cases_fail']} FAIL ({sign(d['cases_fail'])}), {n['cases_blocked']} BLOCKED ({sign(d['cases_blocked'])})",
              f"- Client defects open: {n['defects_open']} ({sign(d['defects_open'])}), high or critical {n['defects_open_high']}",
              f"- Jira: {n['jira_open']} open, {n['jira_active']} active, {n['jira_done']} done "
              f"({sign(d['jira_done'])} done), {n['jira_unassigned']} unassigned, {n['jira_overdue']} overdue"]
    def bullets(items: list[dict]) -> list[str]:
        seen: dict[str, int] = {}
        for e in items:
            t = e["text"] + (f" ({', '.join(e['refs'])})" if e["refs"] else "")
            seen[t] = seen.get(t, 0) + 1
        return [f"- {t}" + (f" (x{c})" if c > 1 else "") for t, c in seen.items()]

    for kind, title in (("fix", "Fixed"), ("defect", "Defects found"), ("run", "Ran"), ("decision", "Decisions"),
                        ("note", "Notes"), ("meeting", "Meetings"), ("access", "Access")):
        if by_kind.get(kind):
            lines += ["", f"## {title}", ""] + bullets(by_kind[kind])
    lines += ["", "## Blockers", ""]
    lines += [f"- {e['text']}" + (f" ({', '.join(e['refs'])})" if e["refs"] else "") for e in by_kind.get("blocker", [])] \
        or ["- none logged"]
    return "\n".join(lines) + "\n"


def kinds_today(ws: Workspace, today: dt.date | None = None) -> Counter:
    today = today or dt.date.today()
    return Counter(e["kind"] for e in events(ws, today, today))
