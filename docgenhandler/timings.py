"""Per-document and per-job timings from evidence you already have, read-only.

Sources (pick with --source, or let the file type decide):
  logs   saved log files (.log/.txt/.out, .gz too): Liberty messages.log/console.log, xPression
         job/batch logs, any text with a timestamp and a job and/or document id on the line
  csv    a job-history export (xDashboard or a SQL query result): job, document, start, end columns
  files  output/archive folders: each file's modification time is a completion event

Nothing here restarts, replays, submits or moves anything. It only reads the paths you pass, and
writes only to a new --out folder.

Timestamps are compared as written (no time-zone conversion): pass evidence from one clock, and
record the zone in your notes. When a document has a single event, its duration is estimated as the
gap since the previous document of the same job, and flagged `estimated`.
"""
from __future__ import annotations

import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import statistics
from dataclasses import asdict, dataclass, field
from pathlib import Path

ISO_TS = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:[.,](\d{1,6}))?")
# Liberty default: [12/13/26, 14:05:01:123 CST]  (older: [12/13/26 14:05:01:123 CST])
LIBERTY_TS = re.compile(r"\[(\d{1,2})/(\d{1,2})/(\d{2,4}),? (\d{1,2}):(\d{2}):(\d{2})[:.,](\d{1,3})")

DEFAULTS = {
    "job_regex": r"(?i)\bjob(?:[ _-]?(?:id|name|no))?\s*[=:#]\s*\"?([A-Za-z0-9_.\-]+)",
    "doc_regex": r"(?i)\b(?:doc(?:ument)?|record|policy|transaction)(?:[ _-]?(?:id|number|no|num))?\s*[=:#]\s*\"?([A-Za-z0-9_.\-]+)",
    "template_regex": r"(?i)\b(?:template|form|document[ _-]?definition)(?:[ _-]?(?:id|name))?\s*[=:#]\s*\"?([A-Za-z0-9_.\-]+)",
    "start_regex": r"(?i)\b(?:start(?:ed|ing)?|begin(?:ning)?|received|picked up)\b",
    "end_regex": r"(?i)\b(?:complete[ds]?|finish(?:ed)?|done|success(?:ful)?|delivered|written|generated|end(?:ed)?)\b",
}
LOG_SUFFIXES = (".log", ".txt", ".out", ".gz")
CSV_COLS = {
    "job": ("job_id", "jobid", "job", "job_name", "jobname", "run_id", "batch_id"),
    "doc": ("document_id", "doc_id", "document", "doc", "record_id", "record", "policy_number", "transaction_id"),
    "template": ("template_id", "template", "form", "document_name", "doc_name"),
    "start": ("start", "start_time", "started", "starttime", "begin", "submitted"),
    "end": ("end", "end_time", "ended", "endtime", "finished", "completed", "complete_time"),
    "status": ("status", "state", "result"),
}


@dataclass
class Event:
    ts: dt.datetime
    job: str = "-"
    doc: str = ""
    template: str = ""
    kind: str = "point"            # start | end | point
    src: str = ""


@dataclass
class Doc:
    job: str
    doc: str
    template: str
    start: dt.datetime
    end: dt.datetime
    seconds: float
    estimated: bool
    src: str = ""


@dataclass
class Job:
    job: str
    docs: int
    start: dt.datetime
    end: dt.datetime
    wall_s: float
    docs_per_min: float
    p50_s: float
    p95_s: float
    max_s: float
    max_gap_s: float
    estimated_docs: int
    templates: dict = field(default_factory=dict)       # template -> [count, p50]
    overlaps: list = field(default_factory=list)        # deploy windows that overlap this job


# --------------------------------------------------------------------------- timestamps

def parse_ts(text: str) -> dt.datetime | None:
    m = ISO_TS.search(text)
    if m:
        frac = (m.group(5) or "0").ljust(6, "0")[:6]
        return dt.datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3)}:{m.group(4)}.{frac}")
    m = LIBERTY_TS.search(text)
    if m:
        mo, d, y, hh, mi, ss, ms = m.groups()
        y = int(y) + (2000 if len(y) == 2 else 0)
        return dt.datetime(y, int(mo), int(d), int(hh), int(mi), int(ss), int(ms.ljust(3, "0")) * 1000)
    return None


def _when(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    t = parse_ts(value.strip())
    if t is None:
        try:
            t = dt.datetime.fromisoformat(value.strip())
        except ValueError:
            raise ValueError(f"cannot read time {value!r}; use ISO like 2026-12-13T14:05:00")
    return t.replace(tzinfo=None)


# --------------------------------------------------------------------------- sources

def _open_text(p: Path):
    if p.suffix.lower() == ".gz":
        return io.TextIOWrapper(gzip.open(p, "rb"), encoding="utf-8", errors="replace")
    return p.open(encoding="utf-8", errors="replace")


def _expand(paths: list[Path], suffixes: tuple[str, ...] | None) -> list[Path]:
    out = []
    for p in paths:
        if p.is_dir():
            out += sorted(f for f in p.rglob("*") if f.is_file() and (suffixes is None or f.suffix.lower() in suffixes))
        elif p.is_file():
            out.append(p)
        else:
            raise FileNotFoundError(p)
    return out


def events_from_logs(paths: list[Path], opts: dict) -> tuple[list[Event], dict]:
    rx = {k: re.compile(opts.get(k) or DEFAULTS[k]) for k in DEFAULTS}
    events, stats = [], {"files": 0, "lines": 0, "timestamped": 0, "used": 0}
    for f in _expand(paths, LOG_SUFFIXES):
        stats["files"] += 1
        last_job = "-"
        with _open_text(f) as fh:
            for line in fh:
                stats["lines"] += 1
                ts = parse_ts(line)
                if ts is None:
                    continue
                stats["timestamped"] += 1
                jm, dm, tm = rx["job_regex"].search(line), rx["doc_regex"].search(line), rx["template_regex"].search(line)
                if jm:
                    last_job = jm.group(1)
                if not (jm or dm):
                    continue
                kind = "end" if rx["end_regex"].search(line) else "start" if rx["start_regex"].search(line) else "point"
                events.append(Event(ts, jm.group(1) if jm else last_job, dm.group(1) if dm else "",
                                    tm.group(1) if tm else "", kind, f.name))
                stats["used"] += 1
    return events, stats


def _col(header: list[str], key: str, override: str | None) -> str | None:
    if override:
        if override not in header:
            raise ValueError(f"column {override!r} not in header {header}")
        return override
    low = {re.sub(r"[\s\-]+", "_", h.lower().strip()): h for h in header}
    return next((low[c] for c in CSV_COLS[key] if c in low), None)


def events_from_csv(paths: list[Path], opts: dict) -> tuple[list[Event], dict]:
    events, stats = [], {"files": 0, "rows": 0, "used": 0}
    for f in _expand(paths, (".csv",)):
        stats["files"] += 1
        with f.open(encoding="utf-8-sig", newline="") as fh:
            rd = csv.DictReader(fh)
            header: list[str] = rd.fieldnames or [] # pyright: ignore[reportAssignmentType]
            cols = {k: _col(header, k, opts.get(f"{k}_col")) for k in CSV_COLS}
            if not cols["job"] or not (cols["start"] or cols["end"]):
                raise ValueError(f"{f.name}: need a job column and a start or end column; header is {header}. "
                                 "Name them with --job-col/--start-col/--end-col.")
            for row in rd:
                stats["rows"] += 1
                job, doc = row[cols["job"]].strip(), row[cols["doc"]].strip() if cols["doc"] else ""
                tmpl = row[cols["template"]].strip() if cols["template"] else ""
                for key, kind in (("start", "start"), ("end", "end")):
                    if cols[key] and row[cols[key]].strip():
                        t: dt.datetime = parse_ts(row[cols[key]]) or _when(row[cols[key]]) # pyright: ignore[reportAssignmentType]
                        events.append(Event(t, job, doc, tmpl, kind, f.name))
                        stats["used"] += 1
    return events, stats


def events_from_files(paths: list[Path], opts: dict) -> tuple[list[Event], dict]:
    jr = re.compile(opts["job_regex"]) if opts.get("job_regex") else None
    tr = re.compile(opts["template_regex"]) if opts.get("template_regex") else None
    events, stats = [], {"files": 0, "used": 0}
    for root in paths:
        for f in _expand([root], None):
            stats["files"] += 1
            if jr:
                m = jr.search(f.name)
                job = m.group(1) if m else "-"
            else:
                rel = f.relative_to(root) if root.is_dir() else Path(f.name)
                job = rel.parts[0] if len(rel.parts) > 1 else root.name
            tm = tr.search(f.name) if tr else None
            ts = dt.datetime.fromtimestamp(f.stat().st_mtime)
            events.append(Event(ts, job, f.stem, tm.group(1) if tm else "", "end", f.name))
            stats["used"] += 1
    return events, stats


def load(paths: list[str], source: str = "auto", **opts) -> tuple[list[Event], dict]:
    ps = [Path(p) for p in paths]
    if source == "auto":
        if all(p.is_file() and p.suffix.lower() == ".csv" for p in ps):
            source = "csv"
        elif all(p.is_file() and p.suffix.lower() in LOG_SUFFIXES for p in ps):
            source = "logs"
        elif all(p.is_dir() for p in ps):
            source = "files"
        else:
            raise ValueError("mixed inputs: pass --source logs|csv|files")
    fn = {"logs": events_from_logs, "csv": events_from_csv, "files": events_from_files}[source]
    events, stats = fn(ps, opts)
    since, until = _when(opts.get("since")), _when(opts.get("until"))
    events = [e for e in events if (not since or e.ts >= since) and (not until or e.ts <= until)]
    stats.update(source=source, events=len(events))
    return events, stats


# --------------------------------------------------------------------------- summaries

def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return s[min(len(s) - 1, max(0, round(q * (len(s) - 1))))]


def documents(events: list[Event]) -> list[Doc]:
    by: dict[tuple[str, str], list[Event]] = {}
    for e in events:
        if e.doc:
            by.setdefault((e.job, e.doc), []).append(e)
    docs = []
    for (job, doc), evs in by.items():
        evs.sort(key=lambda e: e.ts)
        starts = [e.ts for e in evs if e.kind == "start"]
        ends = [e.ts for e in evs if e.kind == "end"]
        start = starts[0] if starts else evs[0].ts
        end = ends[-1] if ends else evs[-1].ts
        tmpl = next((e.template for e in evs if e.template), "")
        docs.append(Doc(job, doc, tmpl, start, end, (end - start).total_seconds(), False, evs[0].src))
    # single-event documents: estimate from the previous document of the same job
    docs.sort(key=lambda d: (d.job, d.end))
    prev_end: dict[str, dt.datetime] = {}
    job_start = {e.job: e.ts for e in sorted(events, key=lambda e: e.ts, reverse=True)}
    for d in docs:
        if d.seconds == 0:
            ref = prev_end.get(d.job, job_start.get(d.job, d.end))
            d.start, d.seconds, d.estimated = ref, max((d.end - ref).total_seconds(), 0.0), True
        prev_end[d.job] = d.end
    return docs


def jobs(events: list[Event], docs: list[Doc], deploys: list[tuple[dt.datetime, dt.datetime, str]] = ()) -> list[Job]: # pyright: ignore[reportArgumentType]
    span: dict[str, list[dt.datetime]] = {}
    for e in events:
        span.setdefault(e.job, []).append(e.ts)
    out = []
    for job, times in span.items():
        ds = sorted((d for d in docs if d.job == job), key=lambda d: d.end)
        start, end = min(times + [d.start for d in ds]), max(times + [d.end for d in ds])
        wall = (end - start).total_seconds()
        secs = [d.seconds for d in ds]
        gaps = [(b.start - a.end).total_seconds() for a, b in zip(ds, ds[1:])] if ds else []
        if ds and all(d.estimated for d in ds):
            gaps = secs
        tm: dict[str, list[float]] = {}
        for d in ds:
            tm.setdefault(d.template or "-", []).append(d.seconds)
        out.append(Job(job, len(ds), start, end, wall, round(len(ds) / (wall / 60), 2) if wall > 0 else 0.0,
                       round(_pct(secs, .5), 3), round(_pct(secs, .95), 3), round(max(secs, default=0.0), 3),
                       round(max(gaps, default=0.0), 3), sum(d.estimated for d in ds),
                       {t: [len(v), round(statistics.median(v), 3)] for t, v in sorted(tm.items())},
                       [lbl for a, b, lbl in deploys if a <= end and b >= start]))
    return sorted(out, key=lambda j: j.start)


def load_deploys(path: str | None) -> list[tuple[dt.datetime, dt.datetime, str]]:
    """CSV with start,end,label (or time,label: a 10-minute window starting at time)."""
    if not path:
        return []
    out = []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        for i, r in enumerate(csv.DictReader(fh), 1):
            r = {k.lower().strip(): (v or "").strip() for k, v in r.items()}
            a = _when(r.get("start") or r.get("time"))
            b = _when(r.get("end")) or a + dt.timedelta(minutes=10) # pyright: ignore[reportOptionalOperand]
            out.append((a, b, r.get("label") or r.get("what") or f"deploy {i}"))
    return out


# --------------------------------------------------------------------------- compare

def compare(all_jobs: list[Job], slow: str, fast: str) -> dict:
    idx = {j.job: j for j in all_jobs}
    for k in (slow, fast):
        if k not in idx:
            raise ValueError(f"job {k!r} not found; jobs seen: {', '.join(sorted(idx)[:20]) or 'none'}")
    s, f = idx[slow], idx[fast]

    def ratio(a, b):
        return round(a / b, 2) if b else None

    metrics = {}
    for m in ("docs", "wall_s", "docs_per_min", "p50_s", "p95_s", "max_s", "max_gap_s"):
        metrics[m] = {"slow": getattr(s, m), "fast": getattr(f, m), "ratio": ratio(getattr(s, m), getattr(f, m))}
    per_t = {}
    for t in sorted(set(s.templates) | set(f.templates)):
        a, b = s.templates.get(t), f.templates.get(t)
        per_t[t] = {"slow_n": a[0] if a else 0, "slow_p50": a[1] if a else None,
                    "fast_n": b[0] if b else 0, "fast_p50": b[1] if b else None,
                    "ratio": ratio(a[1], b[1]) if a and b else None}
    hints = []
    p50r, wallr = metrics["p50_s"]["ratio"], metrics["wall_s"]["ratio"]
    rated = {t: v["ratio"] for t, v in per_t.items() if v["ratio"]}
    if s.overlaps and not f.overlaps:
        hints.append(f"H1 contention: the slow job overlaps deploy windows ({', '.join(s.overlaps)}); the fast one does not.")
    if len(rated) >= 2:
        top = max(rated, key=rated.get) # pyright: ignore[reportCallIssue, reportArgumentType]
        rest = [v for t, v in rated.items() if t != top]
        if rated[top] >= 2 and rated[top] >= 2 * statistics.median(rest):
            hints.append(f"H5 single template: {top} is {rated[top]}x slower per document while the others are "
                         f"about {statistics.median(rest)}x.")
    if p50r and p50r >= 1.5 and not any(h.startswith("H5") for h in hints):
        hints.append(f"Per-document time is {p50r}x across the board: platform-wide (H1-H4). Check GC pauses, "
                     "SQL blocking and share I/O in the same window.")
    if metrics["max_gap_s"]["ratio"] and metrics["max_gap_s"]["ratio"] >= 3 and (not p50r or p50r < 1.5):
        hints.append(f"Documents render at normal speed, but the job waits between them (max gap "
                     f"{s.max_gap_s}s vs {f.max_gap_s}s): queueing, locks or I/O stalls (H1, H3, H4). "
                     "Take thread dumps during a gap.")
    if wallr and wallr >= 1.5 and metrics["docs"]["ratio"] and metrics["docs"]["ratio"] >= wallr * 0.8:
        hints.append(f"The slow job simply has {metrics['docs']['ratio']}x the documents: compare rates (docs/min), not wall time.")
    if not hints:
        hints.append("No clear pattern between these two jobs. Compare a slow and a fast job of the same template "
                     "and size, and add deploy windows with --deploys.")
    return {"slow": asdict(s), "fast": asdict(f), "metrics": metrics, "templates": per_t,
            "hints": hints, "note": "hints are inferred from timings only; confirm with the checklist evidence"}


# --------------------------------------------------------------------------- output

def _fmt(t: dt.datetime) -> str:
    return t.isoformat(sep=" ", timespec="seconds")


def job_table(js: list[Job]) -> str:
    lines = [f"{'job':<24} {'docs':>5} {'start':<19} {'wall s':>9} {'doc/min':>8} {'p50 s':>7} {'p95 s':>7} "
             f"{'max s':>7} {'max gap':>8}  overlaps"]
    for j in js:
        lines.append(f"{j.job[:24]:<24} {j.docs:>5} {_fmt(j.start):<19} {j.wall_s:>9.1f} {j.docs_per_min:>8} "
                     f"{j.p50_s:>7} {j.p95_s:>7} {j.max_s:>7} {j.max_gap_s:>8}  {', '.join(j.overlaps) or '-'}")
    return "\n".join(lines)


def compare_text(c: dict) -> str:
    lines = [f"{'metric':<14} {'slow':>12} {'fast':>12} {'ratio':>7}"]
    for m, v in c["metrics"].items():
        lines.append(f"{m:<14} {v['slow']!s:>12} {v['fast']!s:>12} {v['ratio']!s:>7}")
    if c["templates"]:
        lines += ["", f"{'template':<24} {'slow n':>6} {'p50 s':>8} {'fast n':>6} {'p50 s':>8} {'ratio':>6}"]
        for t, v in c["templates"].items():
            lines.append(f"{t[:24]:<24} {v['slow_n']:>6} {v['slow_p50']!s:>8} {v['fast_n']:>6} {v['fast_p50']!s:>8} {v['ratio']!s:>6}")
    lines += ["", "Hints (inferred):"] + [f"  - {h}" for h in c["hints"]]
    return "\n".join(lines)


def write(out: Path, docs: list[Doc], js: list[Job], stats: dict, cmp: dict | None = None) -> Path:
    out = Path(out)
    if out.exists():
        raise ValueError(f"{out} exists; every timings run writes to a new folder")
    out.mkdir(parents=True)
    with (out / "documents.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["job", "doc", "template", "start", "end", "seconds", "estimated", "src"])
        for d in sorted(docs, key=lambda d: (d.job, d.start)):
            w.writerow([d.job, d.doc, d.template, _fmt(d.start), _fmt(d.end), round(d.seconds, 3), int(d.estimated), d.src])
    with (out / "jobs.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["job", "docs", "start", "end", "wall_s", "docs_per_min", "p50_s", "p95_s", "max_s", "max_gap_s",
                    "estimated_docs", "overlaps"])
        for j in js:
            w.writerow([j.job, j.docs, _fmt(j.start), _fmt(j.end), j.wall_s, j.docs_per_min, j.p50_s, j.p95_s, j.max_s,
                        j.max_gap_s, j.estimated_docs, "; ".join(j.overlaps)])
    md = [f"# Timings report", "", f"Source: {stats.get('source')} · {stats.get('files', 0)} file(s) · "
          f"{stats.get('events', 0)} events · {len(js)} job(s) · {len(docs)} document(s)", "",
          "Times as written in the evidence (no time-zone conversion). `estimated` durations are gaps between "
          "consecutive documents of the same job.", "", "```", job_table(js), "```"]
    if cmp:
        md += ["", f"## Slow `{cmp['slow']['job']}` vs fast `{cmp['fast']['job']}`", "", "```", compare_text(cmp), "```"]
        (out / "compare.json").write_text(json.dumps(cmp, indent=1, default=str), encoding="utf-8")
    (out / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return out