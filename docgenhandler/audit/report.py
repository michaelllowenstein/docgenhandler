"""Audit reports: report.json (schema docgenplus.audit/1), report.md, report.html, jira/<KEY>.txt.

Also the comparison of two report.json files (run vs run, DEV vs TEST, node A vs node B).
"""
from __future__ import annotations

import datetime as dt
import getpass
import html
import json
import platform
import socket
from collections import Counter
from pathlib import Path

from .checks import Result
from .config import AuditConfig, Check

SCHEMA = "docgenplus.audit/1"
ORDER = ["fail", "error", "warn", "skip", "pass"]
ICON = {"pass": "PASS", "warn": "WARN", "fail": "FAIL", "error": "ERROR", "skip": "SKIP"}


def worst(statuses) -> str:
    s = set(statuses)
    return next((o for o in ORDER if o in s), "pass")


def build(cfg: AuditConfig, checks: list[Check], results: list[Result], started: dt.datetime,
          version: str) -> dict:
    by_id = {c.id: c for c in checks}
    rows = []
    for r in results:
        c = by_id[r.id]
        rows.append({"id": r.id, "type": c.type, "title": c.title, "status": r.status,
                     "summary": r.summary, "refs": c.refs, "tags": c.tags, "note": c.note,
                     "duration_ms": r.duration_ms, "evidence": r.evidence})
    refs: dict[str, list[str]] = {}
    for row in rows:
        for ref in row["refs"]:
            refs.setdefault(ref, []).append(row["id"])
    status_by_id = {r["id"]: r["status"] for r in rows}
    return {
        "schema": SCHEMA,
        "tool": f"dgh {version}",
        "audit": cfg.name,
        "environment": cfg.environment,
        "config": {"path": cfg.path, "sha256": cfg.sha256, "vars": cfg.vars},
        "runner": {"host": socket.gethostname(), "user": getpass.getuser(),
                   "platform": platform.platform(), "python": platform.python_version(),
                   "wsl": "microsoft" in platform.release().lower()},
        "started": started.isoformat(timespec="seconds"),
        "finished": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds"),
        "counts": dict(Counter(r["status"] for r in rows)),
        "overall": worst(r["status"] for r in rows),
        "refs": {k: {"status": worst(status_by_id[i] for i in v), "checks": v}
                 for k, v in sorted(refs.items(), key=lambda kv: _refkey(kv[0]))},
        "results": rows,
    }


def _refkey(ref: str):
    p, _, n = ref.rpartition("-")
    return (p, int(n) if n.isdigit() else 0)


def _md_cell(s: str) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def to_markdown(rep: dict) -> str:
    c = rep["counts"]
    out = [f"# Environment audit: {rep['audit']}", "",
           f"- Environment: {rep['environment'] or '-'}",
           f"- Run: {rep['started']} from {rep['runner']['host']} ({'WSL' if rep['runner']['wsl'] else rep['runner']['platform']})",
           f"- Result: **{ICON[rep['overall']]}**: " + ", ".join(f"{c.get(s, 0)} {s}" for s in ORDER if c.get(s)),
           f"- Config: `{Path(rep['config']['path']).name}` sha256 {rep['config']['sha256'][:12]}", ""]
    if rep["refs"]:
        out += ["## Jira items", "", "| Item | Status | Checks |", "|---|---|---|"]
        for ref, v in rep["refs"].items():
            out.append(f"| {ref} | {ICON[v['status']]} | {', '.join(v['checks'])} |")
        out.append("")
    out += ["## Checks", "", "| Status | Check | Result | Jira |", "|---|---|---|---|"]
    for r in sorted(rep["results"], key=lambda r: ORDER.index(r["status"])):
        out.append(f"| {ICON[r['status']]} | {_md_cell(r['title'])} (`{r['id']}`) | "
                   f"{_md_cell(r['summary'])} | {', '.join(r['refs'])} |")
    out += ["", "## Evidence", ""]
    for r in rep["results"]:
        out += [f"### {r['id']}: {ICON[r['status']]}", "", r["summary"], ""]
        if r["note"]:
            out += [f"_Note: {r['note']}_", ""]
        out += ["```json", json.dumps(r["evidence"], indent=2, default=str), "```", ""]
    return "\n".join(out)


def to_html(rep: dict) -> str:
    e = html.escape
    colors = {"pass": "#1a7f37", "warn": "#9a6700", "fail": "#cf222e", "error": "#8250df", "skip": "#6e7781"}
    pill = lambda s: f'<span class="p" style="background:{colors[s]}">{ICON[s]}</span>'
    c = rep["counts"]
    rows = "".join(
        f"<tr><td>{pill(r['status'])}</td><td><b>{e(r['title'])}</b><br><code>{e(r['id'])}</code></td>"
        f"<td>{e(r['summary'])}<details><summary>evidence</summary><pre>{e(json.dumps(r['evidence'], indent=2, default=str))}</pre></details></td>"
        f"<td>{e(', '.join(r['refs']))}</td><td class=n>{r['duration_ms']} ms</td></tr>"
        for r in sorted(rep["results"], key=lambda r: ORDER.index(r["status"])))
    refs = "".join(f"<tr><td>{e(k)}</td><td>{pill(v['status'])}</td><td>{e(', '.join(v['checks']))}</td></tr>"
                   for k, v in rep["refs"].items())
    tiles = "".join(f'<div class=t><div class=v style="color:{colors[s]}">{c.get(s, 0)}</div>{s}</div>' for s in ORDER)
    return f"""<!DOCTYPE html><html lang=en><meta charset=utf-8><title>Audit {e(rep['audit'])}</title>
<style>body{{font:14px system-ui,sans-serif;margin:24px;color:#1f2328;max-width:1200px}}
table{{border-collapse:collapse;width:100%;margin:12px 0}}td,th{{border-bottom:1px solid #d0d7de;padding:6px 8px;text-align:left;vertical-align:top}}
.p{{color:#fff;border-radius:10px;padding:1px 8px;font-size:12px;font-weight:600}}.n{{text-align:right;white-space:nowrap}}
.t{{display:inline-block;border:1px solid #d0d7de;border-radius:6px;padding:8px 16px;margin-right:8px;text-align:center}}
.v{{font-size:24px;font-weight:700}}pre{{background:#f6f8fa;padding:8px;overflow:auto;max-height:300px}}</style>
<h1>Environment audit: {e(rep['audit'])} {pill(rep['overall'])}</h1>
<p>{e(rep['environment'])} · run {e(rep['started'])} from {e(rep['runner']['host'])} · config sha256 {e(rep['config']['sha256'][:12])} · {e(rep['tool'])}</p>
<div>{tiles}</div>
<h2>Jira items</h2><table><tr><th>Item</th><th>Status</th><th>Checks</th></tr>{refs}</table>
<h2>Checks</h2><table><tr><th>Status</th><th>Check</th><th>Result</th><th>Jira</th><th>Time</th></tr>{rows}</table>
</html>"""


def jira_comment(rep: dict, ref: str) -> str:
    """Plain-text evidence block to paste into a Jira comment."""
    v = rep["refs"][ref]
    by_id = {r["id"]: r for r in rep["results"]}
    lines = [f"Environment audit evidence for {ref}: {ICON[v['status']]}",
             f"Audit {rep['audit']} ({rep['environment']}), run {rep['started']} from {rep['runner']['host']}, "
             f"{rep['tool']}, config sha256 {rep['config']['sha256'][:12]}", ""]
    for cid in v["checks"]:
        r = by_id[cid]
        lines.append(f"* [{ICON[r['status']]}] {r['title']}: {r['summary']}")
    lines += ["", "Full report: report.html / report.json in the audit run folder."]
    return "\n".join(lines) + "\n"


def write(rep: dict, out: Path) -> None:
    out.mkdir(parents=True)
    (out / "report.json").write_text(json.dumps(rep, indent=2, default=str) + "\n", encoding="utf-8")
    (out / "report.md").write_text(to_markdown(rep), encoding="utf-8")
    (out / "report.html").write_text(to_html(rep), encoding="utf-8")
    if rep["refs"]:
        (out / "jira").mkdir()
        for ref in rep["refs"]:
            (out / "jira" / f"{ref}.txt").write_text(jira_comment(rep, ref), encoding="utf-8")
    (out / ".complete").write_text("")


# -- comparison -----------------------------------------------------------------------------

VOLATILE = {"connect_ms", "elapsed_ms", "age_hours", "modified", "days_left", "duration_ms",
            "files", "bytes", "scanned_bytes", "trace", "output", "samples"}


def _flat(d, prefix=""):
    if isinstance(d, dict):
        for k, v in d.items():
            if k in VOLATILE:
                continue
            yield from _flat(v, f"{prefix}{k}.")
    else:
        yield prefix.rstrip("."), json.dumps(d, sort_keys=True, default=str)


def diff(a: dict, b: dict) -> dict:
    for r in (a, b):
        if r.get("schema") != SCHEMA:
            raise ValueError(f"not a {SCHEMA} report")
    ra = {r["id"]: r for r in a["results"]}
    rb = {r["id"]: r for r in b["results"]}
    changes = []
    for cid in sorted(set(ra) | set(rb)):
        x, y = ra.get(cid), rb.get(cid)
        if not x or not y:
            changes.append({"id": cid, "change": "added" if y else "removed",
                            "from": x and x["status"], "to": y and y["status"]})
            continue
        ev = sorted(set(_flat(x["evidence"])) ^ set(_flat(y["evidence"])))
        fields = sorted({k for k, _ in ev})
        if x["status"] != y["status"] or fields:
            rank = ORDER.index          # higher is better: fail=0 ... pass=4
            kind = ("regressed" if rank(y["status"]) < rank(x["status"]) else
                    "improved" if rank(y["status"]) > rank(x["status"]) else "evidence")
            changes.append({"id": cid, "change": kind, "from": x["status"], "to": y["status"],
                            "fields": {f: [dict(_flat(x["evidence"])).get(f), dict(_flat(y["evidence"])).get(f)]
                                       for f in fields}})
    return {"a": {"audit": a["audit"], "environment": a["environment"], "started": a["started"]},
            "b": {"audit": b["audit"], "environment": b["environment"], "started": b["started"]},
            "changes": changes}
