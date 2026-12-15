"""Read-only operational helpers that fill gaps next to xDashboard and the Liberty logs.

  logscan    count known failure signatures in Liberty messages.log / console.log / FFDC
             (Quartz 6017, CWNEN1000E, JobBatchRunSL, TRM1801, TRM2001, ULA3701, ...),
             with first/last time and a per-hour histogram. Evidence for CORE-702/707/730.
             Also the IBM i call (corrBatchJob), SOAP 401/403 on xPressionSupport in
             http_access.log, robocopy fatal exits, a missing Policy.XML and missing JDOM
             classes (CORE-707/710/728/770).
  reconcile  one batch run through PFISH: Input -> Archive -> Output by file stem, so an
             uncertain job is checked before anyone proposes a replay (CORE-707/710/728).

Neither command writes to a share or a server.
"""
from __future__ import annotations

import datetime as dt
import re
from collections import Counter, defaultdict
from pathlib import Path

SIGNATURES = {
    "quartz_6017": r"\b6017\b",
    "CWNEN1000E": r"CWNEN1000E",
    "JobBatchRunSL": r"JobBatchRunSL",
    "TRM1801": r"TRM1801",
    "TRM2001": r"TRM2001",
    "ULA3701": r"ULA3701",
    "SQL_truncation": r"(?i)(string or binary data would be truncated|data truncation)",
    "OutOfMemory": r"OutOfMemoryError",
    "FFDC": r"FFDC1015I",
    # CORE-707 Problem B: did the IBM i call arrive, and was it refused?
    "corrBatchJob": r"(?i)corrBatchJob",
    "xPressionSupport_auth": r'"[A-Z]+ /\S*xPressionSupport\S* HTTP/[\d.]+" (401|403)\b',
    # CORE-710 / 728 / 730 / 770: the 9 Dec Policy Print run
    "robocopy_fatal": r"(?i)robocopy\b.*\b(error ?level|exit code|ERROR)\D{0,4}(8|16)\b",
    "PolicyXML_missing": r"(?i)Policy\.XML\b.*(FileNotFound|not found|cannot find|missing|does not exist)",
    "JDOM_missing": r"(?i)(NoClassDefFoundError|ClassNotFoundException)\S*\s*:?\s*org[./]jdom",
}
# Signatures that only show a job or call arrived; their presence alone is not a failure.
INFO = {"corrBatchJob", "FFDC"}
# [15/Dec/2026:10:45:01 -0600] in Liberty http_access.log (NCSA format)
NCSA_TS = re.compile(r"\[(\d{1,2})/([A-Za-z]{3})/(\d{4}):(\d{2}):(\d{2}):(\d{2})")
MONTHS = {m: i for i, m in enumerate(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
# [12/9/26 9:00:01:000 EST] 0000002a QuartzScheduler_Worker-1 E Error 6017 ...
LIBERTY_TS = re.compile(r"^\[(\d{1,2})/(\d{1,2})/(\d{2,4}),? (\d{1,2}):(\d{2}):(\d{2})[:.,](\d{3})")
LIBERTY_SEV = re.compile(r"^\[[^\]]+\]\s+\S+\s+\S+\s+([EWIAFO])\s")


def _ts(line: str) -> dt.datetime | None:
    m = LIBERTY_TS.match(line)
    if not m:
        n = NCSA_TS.search(line[:120])
        if n and n.group(2).title() in MONTHS:
            d, mon, y, h, mi, s = n.groups()
            try:
                return dt.datetime(int(y), MONTHS[mon.title()], int(d), int(h), int(mi), int(s))
            except ValueError:
                return None
        return None
    mo, d, y, h, mi, s, _ = m.groups()
    y = int(y) + (2000 if len(y) == 2 else 0)
    try:
        return dt.datetime(y, int(mo), int(d), int(h), int(mi), int(s))
    except ValueError:
        return None


def logscan(paths: list[Path], extra: dict[str, str] | None = None, since: dt.datetime | None = None) -> dict:
    sigs = {k: re.compile(v) for k, v in {**SIGNATURES, **(extra or {})}.items()}
    counts: Counter = Counter()
    first: dict[str, str] = {}
    last: dict[str, str] = {}
    hourly: dict[str, Counter] = defaultdict(Counter)
    severity: Counter = Counter()
    files = []
    for p in paths:
        targets = sorted(f for ext in ("*.log", "*.txt", "*.out", "*.err") for f in p.rglob(ext)) if p.is_dir() else [p]
        for f in targets:
            files.append(str(f))
            cur = None
            with f.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    t = _ts(line) or cur
                    cur = t
                    if since and t and t < since:
                        continue
                    sm = LIBERTY_SEV.match(line)
                    if sm:
                        severity[sm.group(1)] += 1
                    for name, rx in sigs.items():
                        if rx.search(line):
                            counts[name] += 1
                            stamp = t.isoformat(sep=" ") if t else ""
                            first.setdefault(name, stamp)
                            last[name] = stamp
                            if t:
                                hourly[name][t.strftime("%Y-%m-%d %H:00")] += 1
    return {"files": files, "counts": {k: counts.get(k, 0) for k in sigs},
            "first": first, "last": last, "severity": dict(severity),
            "hourly": {k: dict(sorted(v.items())) for k, v in hourly.items()}}


def _stems(d: Path | None, pattern: str) -> dict[str, list[Path]]:
    out: dict[str, list[Path]] = defaultdict(list)
    if d is None:
        return out
    if not d.exists():
        raise FileNotFoundError(f"{d} not found (is the share mounted?)")
    for p in d.rglob(pattern):
        if p.is_file():
            stem = p.name.split(".")[0]
            out[stem].append(p)
    return out


def reconcile(input_dir: Path | None, archive_dir: Path | None, output_dir: Path | None, pattern: str = "*",
              key: str | None = None, stale_minutes: int = 30, now: dt.datetime | None = None) -> dict:
    """Match files by stem (or by a regex `key` with one group) across the three folders."""
    now = now or dt.datetime.now()
    rx = re.compile(key) if key else None

    def keyed(d):
        res: dict[str, list[Path]] = defaultdict(list)
        for stem, files in _stems(d, pattern).items():
            k = stem
            if rx:
                m = rx.search(stem)
                if not m:
                    continue
                k = m.group(1)
            res[k] += files
        return res
    inp, arc, outp = keyed(input_dir), keyed(archive_dir), keyed(output_dir)
    keys = sorted(set(inp) | set(arc) | set(outp))
    rows, summary = [], Counter()
    for k in keys:
        waiting = [p for p in inp.get(k, [])]
        oldest = min((dt.datetime.fromtimestamp(p.stat().st_mtime) for p in waiting), default=None)
        if waiting and oldest and (now - oldest).total_seconds() > stale_minutes * 60:
            state = "stuck_in_input"
        elif waiting:
            state = "waiting"
        elif k in arc and k in outp:
            state = "complete"
        elif k in arc:
            state = "archived_no_output"
        elif k in outp:
            state = "output_no_archive"
        else:
            state = "unknown"
        summary[state] += 1
        rows.append({"key": k, "state": state, "input": len(inp.get(k, [])), "archive": len(arc.get(k, [])),
                     "output": len(outp.get(k, [])),
                     "input_since": oldest.isoformat(sep=" ", timespec="minutes") if oldest else ""})
    return {"summary": dict(summary), "items": rows}
