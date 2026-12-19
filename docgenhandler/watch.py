"""Continuous defect detection: read what arrives (batch and server logs, intake XML, job history,
the repository document list, PFISH folders), turn it into findings, cluster the findings by root
cause, and keep a ledger so each run reports only what is NEW, what came BACK, and what went quiet.

  dgh watch scan PATH...      one-off: findings for files or folders, no ledger
  dgh watch run               every source in watch.toml, incremental, ledger + digest; exit 1 on new errors
  dgh watch status            the ledger: open, acked and resolved clusters
  dgh watch ack FP --note     accept a known cause (approved difference, owned elsewhere); stays visible
  dgh watch ticket FP         a ticket-ready defect record for one cluster (printed / written; never filed)

Read-only by design. It reads the paths in watch.toml (copies or read-only mounts) and writes only
under <workspace>/watch/ (git-ignored). It never submits, replays, moves or deletes anything, and it
never sends anything anywhere: the digest is a file for a person to share.

Identifiers are redacted. Policy numbers and GUIDs in subjects and evidence become stable HMAC tokens
(DGH_MASK_SALT) that keep the two-letter state prefix, e.g. KS_9955655203_102907__ -> KS-d1f3a9c2.
Without the salt, tokens are per-run ordinals (KS-#1) and the run says so.

A finding's cluster key never contains a per-document value, so one shared cause (a missing jar, an
unmapped field, a missing state endorsement) is ONE cluster with a count and sample subjects, not
two thousand lines.
"""
from __future__ import annotations

import csv
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import tomllib
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path

from . import inventory, ops, preflight

SEVERITIES = ["info", "warning", "error"]
# first-divergence order from the project workflow: the earliest layer is the lead
LAYERS = ["environment", "server", "batch", "intake", "data", "binding", "content", "render", "delivery",
          "schedule", "inventory"]
STATE_DIR = "watch"


# --------------------------------------------------------------------------- findings

@dataclass
class Finding:
    check: str            # e.g. env.class_missing
    severity: str         # info | warning | error
    layer: str            # one of LAYERS
    key: str              # cluster key: never a per-document value
    title: str
    subject: str = ""     # redacted document / job / template the finding is about
    evidence: str = ""    # file:line (file name only)
    detail: str = ""
    hint: str = ""        # next discriminating check
    source: str = ""      # source kind: log, intake, doclist, jobs, pfish
    ts: str = ""          # event time as written in the evidence
    template: str = ""    # BDT / template name when the evidence names it

    @property
    def fp(self) -> str:
        return hashlib.sha1(f"{self.check}|{self.key}".encode("utf-8")).hexdigest()[:10]


class Redactor:
    """Stable pseudonyms for GUIDs and policy numbers. Keeps a two-letter state prefix."""
    GUID = re.compile(r"\b([A-Z]{2})?_?(\d{6,12})_+\d*_*")
    POLICY = re.compile(r"(?<![\d.])\d{9,12}(?![\d.])")

    def __init__(self, salt: str | None = None):
        self.salt = salt if salt is not None else os.environ.get("DGH_MASK_SALT", "")
        self._ord: dict[str, str] = {}

    @property
    def stable(self) -> bool:
        return bool(self.salt)

    def token(self, value: str, prefix: str = "") -> str:
        value = value.strip()
        if not value:
            return value
        lead = f"{prefix}-" if prefix else "doc-"
        if self.salt:
            return lead + hmac.new(self.salt.encode(), value.encode(), hashlib.sha256).hexdigest()[:8]
        return self._ord.setdefault(value, f"{lead}#{len(self._ord) + 1}")

    def guid(self, guid: str) -> str:
        m = re.match(r"^([A-Z]{2})_", guid)
        return self.token(guid, m.group(1) if m else "")

    def text(self, s: str) -> str:
        s = self.GUID.sub(lambda m: self.guid(m.group(0)), s)
        s = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "<ip>", s)
        s = re.sub(r"\b[0-9a-f]{1,4}(?::[0-9a-f]{0,4}){4,7}(?:%\S+)?", "<ip>", s, flags=re.I)
        return self.POLICY.sub(lambda m: self.token(m.group(0)), s)


# --------------------------------------------------------------------------- config

DEFAULT_CONFIG: dict = {
    "watch": {"fail_on": "error", "resolve_after": 2, "max_subjects": 8, "interval_minutes": 0},
    "sources": {},
    "required_content": [],
    "known_test_fields": ["TEST_"],
    "policy": [],
    "signature": [],
}


def load_config(path: Path | None) -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if path and path.exists():
        with path.open("rb") as fh:
            user = tomllib.load(fh)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
        cfg["_root"] = str(path.parent)
    return cfg


def _resolve(cfg: dict, p: str) -> Path:
    q = Path(os.path.expandvars(os.path.expanduser(p)))
    return q if q.is_absolute() or "_root" not in cfg else Path(cfg["_root"]) / q


# --------------------------------------------------------------------------- batch and server logs

# 2026-12-10 10:22:07.177 [StandardInstantiationWorker_1] 42702 FATAL - [GUID=AK_..._650013__]org.jdom...
XBATCH = re.compile(r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})(?:[.,]\d+)?\s+\[([^\]]+)\]\s+\d+\s+"
                    r"(TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL|SEVERE)\s+-\s?(?:\[GUID=([^\]]*)\])?(.*)$")
ISO_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2})(?:[.,]\d+)?\s+(.*)$")
LIBERTY_LINE = re.compile(r"^\[(\d{1,2}/\d{1,2}/\d{2,4},? \d{1,2}:\d{2}:\d{2})[:.,]\d+[^\]]*\]\s+\S+\s+\S+\s+([EWIAFO])\s+(.*)$")

# (check, severity, layer, regex, title, hint). First match wins for a record. {0},{1}.. = regex groups.
SIGNATURES: list[tuple[str, str, str, str, str, str]] = [
    ("env.class_missing", "error", "environment",
     r"(?:NoClassDefFoundError|ClassNotFoundException):?\s+([\w.$/]+)",
     "Java class {0} is not on the batch/Liberty classpath",
     "List the jars in the 23.4 xBatch and Liberty shared lib folders and compare with the 4.6 server "
     "(dgh audit run --only CORE-707). A class missing for every document is environment, not template."),
    ("batch.fatal_stop", "error", "batch", r"BATRUN3150",
     "BatchRunner stopped on fatal errors (BATRUN3150)",
     "Consequence, not cause: read the first FATAL before it in the same worker thread."),
    ("binding.op_field_unresolved", "warning", "binding",
     r"Failed to resolve OP field named (\S+) from (\w+):(\w+)\s*:\s*(\w+)",
     "Output-profile field {0} not resolved from {1}:{2}.{3}",
     "Check whether {2}/{3} is present in the intake records (the run correlates this when intake is "
     "configured). Absent in the data = data/feed; present = output-profile or data-source mapping."),
    ("content.textpiece_skipped", "warning", "content",
     r"No text piece matching attribute mappings.*?Content group name is (.+?)\s*$",
     "No text piece matched for content group '{0}'",
     "Compare the content group's attribute mappings (state, product, form) in Designer with the 4.6 "
     "repository; a missing state version means a policy prints without its endorsement."),
    ("data.sql_truncation", "error", "data",
     r"(?i)string or binary data would be truncated|data truncation",
     "SQL truncation while writing", "Find the column and the over-length value (dgh pf validate; CORE-764)."),
    ("delivery.robocopy_failed", "error", "delivery",
     r"(?i)robocopy\b.*\b(?:error ?level|exit code)\D{0,4}(8|9|1[0-6])\b",
     "robocopy failed (exit code {0})", "Exit 8+ means files were not copied: check share permissions "
     "for the service identity and reconcile PFISH output (dgh ops reconcile)."),
    ("intake.file_missing", "error", "intake",
     r"(?i)([\w.-]+\.xml)\b.*(?:FileNotFound|not found|cannot find|does not exist)",
     "Expected intake file {0} not found", "Check the intake share and the upstream drop time before any replay."),
    ("batch.exception", "error", "batch", r"^\s*((?:org|com|java|javax)\.[\w.$]+(?:Exception|Error))\s*$",
     "Exception {0} logged without a message", "Read the stack trace under it; the Caused by line is the lead."),
    ("batch.worker_interrupted", "info", "batch", r"IDocQueueStreamingWorker is interrupted",
     "Streaming workers interrupted (follows a fatal stop)", ""),
    ("server.out_of_memory", "error", "server", r"OutOfMemoryError",
     "Java heap exhausted", "Check -Xmx in jvm.options against the 4.6 setting and the batch size."),
]
# Liberty/server signatures already curated in `dgh ops logscan`; matched after SIGNATURES
OPS_SIG = {k: re.compile(v) for k, v in ops.SIGNATURES.items()}
COMPILED = [(c, s, l, re.compile(rx), t, h) for c, s, l, rx, t, h in SIGNATURES]


def _norm(msg: str) -> str:
    """A message with its variable parts removed: the key for an unclassified error."""
    m = re.sub(r"\[GUID=[^\]]*\]", "", msg)
    m = re.sub(r"\d+", "#", m)
    m = re.sub(r"'[^']*'|\"[^\"]*\"", "'…'", m)
    return re.sub(r"\s+", " ", m).strip()[:140]


def _records(path: Path):
    """Yield (line_no, ts, level, guid, message, continuation_text) for xBatch, Liberty or plain ISO logs."""
    cur = None
    with path.open(encoding="utf-8", errors="replace") as fh:
        for n, raw in enumerate(fh, 1):
            line = raw.rstrip("\n")
            m = XBATCH.match(line)
            if m:
                if cur:
                    yield cur
                ts, _thread, lvl, guid, msg = m.groups()
                cur = [n, ts, {"WARNING": "WARN", "SEVERE": "ERROR"}.get(lvl, lvl), guid or "", msg, []]
                continue
            m = LIBERTY_LINE.match(line)
            if m:
                if cur:
                    yield cur
                lv = {"E": "ERROR", "W": "WARN", "F": "FATAL"}.get(m.group(2), "INFO")
                cur = [n, m.group(1), lv, "", m.group(3), []]
                continue
            m = ISO_LINE.match(line)
            if m:
                if cur:
                    yield cur
                cur = [n, m.group(1), "", "", m.group(2), []]
                continue
            if cur is not None and line.strip():
                if len(cur[5]) < 40:
                    cur[5].append(line.strip())
            elif cur is None and line.strip():
                cur = [n, "", "", "", line, []]
    if cur:
        yield cur


def scan_log(path: Path, red: Redactor, cfg: dict | None = None) -> tuple[list[Finding], dict]:
    """Findings and a job summary for one batch, server or post-batch log."""
    cfg = cfg or DEFAULT_CONFIG
    extra = [(s.get("check", f"custom.{s['name']}"), s.get("severity", "warning"), s.get("layer", "batch"),
              re.compile(s["regex"]), s.get("title", s["name"]), s.get("hint", ""))
             for s in cfg.get("signature", [])]
    sigs = extra + COMPILED
    required = {c.casefold() for c in cfg.get("required_content", [])}
    test_prefixes = tuple(cfg.get("known_test_fields", []))
    out: list[Finding] = []
    job = {"file": path.name, "server": "", "output_profile": "", "start": "", "end": "", "ms": None,
           "errlevel": None, "complete": False, "documents": {}, "levels": Counter(), "templates": {}}
    docs: dict[str, Counter] = defaultdict(Counter)
    templates: dict[str, str] = {}
    seen_tpl: set[str] = set()

    for n, ts, lvl, guid, msg, cont in _records(path):
        if ts:
            job["start"] = job["start"] or ts
            job["end"] = ts
        if lvl:
            job["levels"][lvl] += 1
        if m := re.search(r"running on ([\w.-]+?):\d+", msg):
            job["server"] = m.group(1)
        if m := re.search(r"Output Profile ID = (\d+)", msg):
            job["output_profile"] = job["output_profile"] or m.group(1)
        if m := re.search(r"error level of (\d+)", msg):
            job["errlevel"] = int(m.group(1))
        if "BATRUNJOB_IS_COMPLETE" in msg:
            job["complete"] = True
        if m := re.search(r"Job takes (\d+) ms", msg):
            job["ms"] = int(m.group(1))
        subject = red.guid(guid) if guid else ""
        if guid:
            docs[subject]["seen"] += 1
        if m := re.search(r"BDT_?Name is\s*:?\s*([\w.-]+)", msg):
            templates[subject] = m.group(1)
            job["templates"][m.group(1)] = job["templates"].get(m.group(1), 0) + (subject not in seen_tpl)
            seen_tpl.add(subject)
        text = msg if not cont else msg + " " + " ".join(c for c in cont if c.startswith("Caused by"))
        hit = None
        for check, sev, layer, rx, title, hint in sigs:
            mm = rx.search(text)
            if mm:
                hit = (check, sev, layer, mm.groups(), title, hint)
                break
        if hit is None and lvl in ("", "WARN", "ERROR", "FATAL"):   # TRM1801 is also a BDT name on DEBUG lines
            for name, rx in OPS_SIG.items():
                if rx.search(text):
                    sev = "info" if name in ops.INFO else "error"
                    hit = (f"server.{name}", sev, "server", (), f"Known server signature {name}",
                           "See dgh ops logscan for counts per hour; line the first one up with the job ID.")
                    break
        if hit is None and lvl in ("ERROR", "FATAL"):
            hit = ("log.unclassified", "warning" if lvl == "ERROR" else "error", "batch", (),
                   f"Unclassified {lvl}: {red.text(_norm(msg))}", "Add a [[signature]] in watch.toml once understood.")
            key = _norm(msg)
        else:
            key = None
        if hit is None:
            continue
        check, sev, layer, groups, title, hint = hit
        groups = tuple(g or "" for g in groups)
        if check == "env.class_missing":
            groups = (groups[0].replace("/", "."),)
        if key is None:
            key = "|".join(groups) if groups else check
        if check == "content.textpiece_skipped" and groups and groups[0].casefold() in required:
            sev = "error"
            title += " (required content)"
        if check == "binding.op_field_unresolved" and groups and test_prefixes and groups[0].startswith(test_prefixes):
            sev = "info"
            hint = ("Field name marks it as a test-only output-profile field; confirm it should exist in this "
                    "output profile, then ack it. " + hint)
        if check == "env.class_missing":
            key = groups[0]                     # one cluster per class, whatever the wrapper exception
        out.append(Finding(check, sev, layer, key, title.format(*groups), subject,
                           f"{path.name}:{n}", red.text(msg.strip())[:240], hint.format(*groups) if hint else "",
                           "log", ts, templates.get(subject, "")))
        if subject:
            docs[subject][sev] += 1

    for s, c in docs.items():
        job["documents"][s] = "failed" if c["error"] else ("warnings" if c["warning"] else "ok")
    job["levels"] = dict(job["levels"])
    if job["errlevel"]:
        detail = f"exit error level {job['errlevel']}"
        title = f"Batch job exited with error level {job['errlevel']}"
        hint = "First FATAL in this log is the lead; reconcile input/archive/output before proposing a replay."
        if job["complete"]:
            title += " although it logged 'Job has completed'"
            hint = ("A scheduler or monitor that checks for 'Job has completed' will show this run green. "
                    "Gate on the exit level instead. " + hint)
        out.append(Finding("batch.exit_nonzero", "error", "batch", f"errlevel={job['errlevel']}", title,
                           f"job:{path.stem}", path.name, detail, hint, "log", job["end"]))
    missing = {f.key: f for f in out if f.check == "env.class_missing"}
    for f in out:      # a bare "org.jdom.JDOMException" line is the same missing class, not a second cause
        if f.check == "batch.exception" and f.key in missing:
            m = missing[f.key]
            f.check, f.layer, f.title, f.hint, f.detail = m.check, m.layer, m.title, m.hint, m.detail
    failed = [d for d, s in job["documents"].items() if s == "failed"]
    if job["documents"] and len(failed) == len(job["documents"]) and len(failed) > 1:
        out.append(Finding("batch.all_documents_failed", "error", "batch", "all", "Every document in the job failed",
                           f"job:{path.stem}", path.name, f"{len(failed)} of {len(job['documents'])} documents",
                           "Same failure on every document points at environment or a shared asset, not one template.",
                           "log", job["end"]))
    return out, job


# --------------------------------------------------------------------------- intake XML: business and policy rules

def _first(rec, xp: str) -> str:
    r = rec.xpath(xp)
    if not r:
        return ""
    v = r[0]
    return (v if isinstance(v, str) else (v.text or "")).strip()


MASK_TOKEN = re.compile(r"^H[0-9A-F]{10}$")    # what `dgh pf mask` writes for hashed values


def _masked(*values: str) -> bool:
    return any(MASK_TOKEN.match(v or "") for v in values)


def _rel(e, rec) -> str:
    names = []
    while e is not None and e is not rec:
        names.append(preflight.etree.QName(e).localname)
        e = e.getparent()
    return "/".join(reversed(names))


def _present(rec, xp: str) -> bool:
    return bool(rec.xpath(xp))


def _when(rec, cond: dict | None) -> bool:
    if not cond:
        return True
    for xp, want in cond.items():
        have = _first(rec, xp)
        if isinstance(want, list):
            if have not in want:
                return False
        elif have != str(want):
            return False
    return True


def check_policy_rule(rec, rule: dict) -> str | None:
    """None when the record passes; otherwise a short reason (no values that identify a person)."""
    if not _when(rec, rule.get("when")):
        return None
    kind = rule["kind"]
    f = rule.get("field", "")
    v = _first(rec, f) if f else ""
    if kind == "required":
        return None if v else f"{f} empty or missing"
    if kind == "same":                        # every listed xpath carries the same value
        vals = {xp: _first(rec, xp) for xp in rule["fields"] if _present(rec, xp)}
        return None if len(set(vals.values())) <= 1 else "differs across " + ", ".join(vals)
    if kind == "format":                      # field equals a template of other fields, e.g. "{City}, {State} {Zip}"
        if not v or _masked(v):
            return None
        names = re.findall(r"\{([^}]+)\}", rule["template"])
        want = rule["template"]
        base = f.rsplit("/", 1)[0] if "/" in f else "."
        for nme in names:
            want = want.replace("{" + nme + "}", _first(rec, f"{base}/{nme}"))
        return None if " ".join(v.split()).casefold() == " ".join(want.split()).casefold() else f"{f} does not match {rule['template']}"
    if kind == "contains":                    # field contains the value of other_field (e.g. Extra_String ends with state)
        o = _first(rec, rule["other"])
        if not v or not o or _masked(v, o):
            return None
        ok = v.endswith(o) if rule.get("at") == "end" else (o in v)
        return None if ok else f"{f} does not carry {rule['other']}"
    if kind == "date_order":                  # field <= other (both ISO dates)
        o = _first(rec, rule["other"])
        try:
            a, b = dt.date.fromisoformat(v[:10]), dt.date.fromisoformat(o[:10])
        except ValueError:
            return None
        return None if a <= b else f"{f} is after {rule['other']}"
    if kind == "sentinel":                    # placeholder values that must not print
        return f"{f} holds placeholder value" if v in [str(x) for x in rule["values"]] else None
    if kind == "one_of":
        return None if not v or v in [str(x) for x in rule["values"]] else f"{f} value not in the allowed list"
    if kind == "max_length":
        return None if len(v) <= int(rule["max"]) else f"{f} longer than {rule['max']}"
    if kind == "numeric_sum":                 # field == sum(others) within tolerance
        try:
            total = sum(float(_first(rec, xp) or 0) for xp in rule["others"])
            return None if not v or abs(float(v) - total) <= float(rule.get("tolerance", 0.01)) else \
                f"{f} != sum of {len(rule['others'])} parts"
        except ValueError:
            return f"{f} or a part is not numeric"
    raise ValueError(f"unknown policy rule kind {kind!r} in rule {rule.get('name')}")


def scan_intake(paths: list[Path], red: Redactor, cfg: dict, pf_cfg: dict) -> tuple[list[Finding], dict]:
    """Pre-flight (schema, fields, encoding) plus cross-field policy rules, per record."""
    out: list[Finding] = []
    record_xp = pf_cfg.get("record_xpath", "/Print_Requests/Print_Request")
    id_xp = pf_cfg.get("record_id_xpath", "Header/Policy_Number")
    presence: Counter = Counter()
    n_records = 0
    for p in paths:
        if pf_cfg:
            res = preflight.validate_file(p, pf_cfg)
            for f in res.findings:
                if f.level == "info":
                    continue
                out.append(Finding(f"intake.{f.code}", f.level if f.level in SEVERITIES else "warning", "intake",
                                   f"{f.code}|{_norm(red.text(f.message))[:80]}", f"Pre-flight {f.code}: {preflight.CODES.get(f.code, ('', f.code))[1] or f.code}",
                                   f"file:{red.text(p.name)}", f"{red.text(p.name)}:{f.line or ''}",
                                   red.text(f.message)[:240], f"dgh pf explain {f.code}", "intake"))
        try:
            tree = preflight.etree.parse(str(p), preflight.secure_parser())
        except preflight.etree.XMLSyntaxError:
            continue
        for rec in tree.xpath(record_xp):
            n_records += 1
            rid = red.text(_first(rec, id_xp)) or f"record#{n_records}"
            for rel in {_rel(e, rec) for e in rec.iter() if e is not rec and isinstance(e.tag, str)}:
                presence[rel.casefold()] += 1
            for rule in cfg.get("policy", []):
                why = check_policy_rule(rec, rule)
                if why:
                    out.append(Finding(f"policy.{rule['name']}", rule.get("severity", "warning"),
                                       rule.get("layer", "data"), rule["name"], rule.get("title", rule["name"]),
                                       rid, f"{red.text(p.name)}:{rec.sourceline}", why, rule.get("hint", ""), "intake"))
    return out, {"records": n_records, "presence": dict(presence)}


def correlate(findings: list[Finding], intake_stats: dict) -> None:
    """Name the first divergent layer for unresolved output-profile fields using the intake data."""
    pres = intake_stats.get("presence") or {}
    total = intake_stats.get("records") or 0
    if not total:
        return
    for f in findings:
        if f.check != "binding.op_field_unresolved":
            continue
        parts = f.key.split("|")
        if len(parts) < 4:
            continue
        group, col = parts[2], parts[3]
        n = pres.get(f"{group}/{col}".casefold(), 0)
        if n == 0:
            f.layer = "data"
            f.detail = f"{group}/{col} absent in all {total} intake record(s): data/feed, not the template. " + f.detail
        else:
            f.detail = f"{group}/{col} present in {n} of {total} intake record(s): check the data-source mapping. " + f.detail


# --------------------------------------------------------------------------- job history, document list, PFISH

def scan_jobs(paths: list[str], cfg: dict) -> list[Finding]:
    """Throughput and size regressions per job against the median of the other jobs."""
    from . import timings
    import statistics
    csvs = [p for p in paths if p.lower().endswith(".csv")]
    logs = [p for p in paths if p not in csvs]
    events = []
    for group, kind in ((csvs, "csv"), (logs, "logs")):
        if group:
            events += timings.load(group, kind)[0]
    docs = timings.documents(events)
    js = timings.jobs(events, docs)
    w = cfg.get("jobs", {})
    slow, drop = float(w.get("slow_ratio", 0.5)), float(w.get("drop_ratio", 0.5))
    out = []
    for j in js:
        others = [o for o in js if o.job != j.job]
        if not others:
            continue
        med_rate = statistics.median(o.docs_per_min for o in others)
        med_docs = statistics.median(o.docs for o in others)
        if j.docs == 0:
            out.append(Finding("jobs.empty", "error", "schedule", "empty", "Job produced no documents",
                               f"job:{j.job}", "", "", "Check intake for the run and the job's trigger.", "jobs",
                               j.start.isoformat(sep=" ")))
        if med_rate and j.docs_per_min < med_rate * slow:
            out.append(Finding("jobs.slow", "warning", "schedule", "slow",
                               f"Job throughput under {int(slow * 100)}% of the median",
                               f"job:{j.job}", "", f"{j.docs_per_min} docs/min vs median {med_rate:.1f}",
                               "dgh timings compare --slow <this> --fast <a normal job> (H1-H5 hints).", "jobs",
                               j.start.isoformat(sep=" ")))
        if med_docs and j.docs < med_docs * drop:
            out.append(Finding("jobs.volume_drop", "warning", "schedule", "volume_drop",
                               f"Job volume under {int(drop * 100)}% of the median",
                               f"job:{j.job}", "", f"{j.docs} documents vs median {med_docs:.0f}",
                               "Compare the intake file count for the run (dgh ops reconcile).", "jobs",
                               j.start.isoformat(sep=" ")))
    return out


def scan_doclist(path: Path, previous: dict | None, cfg: dict) -> tuple[list[Finding], dict]:
    """Repository hygiene and drift since the last export: what blocks migration, what changed."""
    prof = inventory.load_profile(cfg.get("inventory"))
    res = inventory.analyze(inventory.read_rows(path), prof)
    out = []
    snap = {}
    for d in res["documents"]:
        if d["role"] == "invalid":
            continue
        snap[d["document_id"]] = {"name": d["name"], "role": d["role"], "checked_out": bool(d["checked_out_by"]),
                                  "needs_compile": d.get("needs_compile") == "1"}
        if d["role"] == "production" and d.get("needs_compile") == "1":
            out.append(Finding("inventory.needs_compile", "warning", "inventory", "needs_compile",
                               "Production document flagged NEEDS_COMPILE", d["name"], path.name, f"id {d['document_id']}",
                               "Compile in Designer before validation, or results reflect an uncompiled version.", "doclist"))
        if d["checked_out_by"]:
            out.append(Finding("inventory.checked_out", "warning", "inventory", "checked_out",
                               "Document checked out (Designer lock)", d["name"], path.name, "checked out",
                               "A checked-out document cannot be migrated or promoted; ask the owner to check in.", "doclist"))
    for f in res["orphans"]:
        if f.get("backup") or f.get("variant"):
            out.append(Finding("inventory.no_production", "warning", "inventory", "no_production",
                               "Family has copies but no production document", f["family"], path.name, "",
                               "Decide which copy is live before it enters the validation matrix.", "doclist"))
    if previous:
        for did, d in snap.items():
            p = previous.get(did)
            if p is None:
                sev = "info" if d["role"] != "production" else "warning"
                out.append(Finding("inventory.new_document", sev, "inventory", f"new_{d['role']}",
                                   f"New {d['role']} document since the last export", d["name"], path.name, f"id {did}",
                                   "Add it to the matrix if it is in scope (dgh matrix add).", "doclist"))
            elif p["role"] != d["role"]:
                out.append(Finding("inventory.role_changed", "warning", "inventory", "role_changed",
                                   "Document role changed since the last export", d["name"], path.name,
                                   f"{p['role']} -> {d['role']}", "Rename or retire, then re-run dgh inventory import.", "doclist"))
        for did in set(previous) - set(snap):
            out.append(Finding("inventory.removed", "warning", "inventory", "removed",
                               "Document no longer in the export", previous[did]["name"], path.name, f"id {did}",
                               "Confirm it was retired on purpose; matrix rows that use it become BLOCKED.", "doclist"))
    return out, snap


def scan_pfish(src: dict, cfg: dict) -> list[Finding]:
    rep = ops.reconcile(*(Path(src[k]) if src.get(k) else None for k in ("input", "archive", "output")),
                        src.get("glob", "*"), src.get("key"), int(src.get("stale_minutes", 30)))
    out = []
    for r in rep["items"]:
        if r["state"] in ("stuck_in_input", "archived_no_output", "output_no_archive"):
            sev = "error" if r["state"] in ("stuck_in_input", "archived_no_output") else "warning"
            out.append(Finding(f"delivery.{r['state']}", sev, "delivery", r["state"],
                               {"stuck_in_input": "Input file not picked up",
                                "archived_no_output": "Input archived but no output produced",
                                "output_no_archive": "Output without an archived input"}[r["state"]],
                               r["key"], "", f"in={r['input']} arc={r['archive']} out={r['output']} {r['input_since']}",
                               "Check job history and the agreed trigger before proposing a replay.", "pfish"))
    return out


# --------------------------------------------------------------------------- auto-detecting one-off scan

def detect(p: Path) -> str:
    s = p.suffix.lower()
    if s in (".log", ".txt", ".out"):
        return "log"
    if s == ".xml":
        return "intake"
    if s == ".csv":
        with p.open(encoding="utf-8-sig", errors="replace") as fh:
            head = {c.strip().upper() for c in fh.readline().split(",")}
        if {"DOCUMENT_ID", "NAME"} <= head:
            return "doclist"
        return "jobs"
    return "log"


def _files(paths: list[Path], kinds: tuple[str, ...]) -> list[Path]:
    out = []
    for p in paths:
        if p.is_dir():
            out += sorted(q for q in p.rglob("*") if q.is_file() and detect(q) in kinds)
        elif p.exists():
            out.append(p)
        else:
            raise FileNotFoundError(f"{p} not found (is the share mounted or the copy in place?)")
    return out


def scan(paths: list[Path], kind: str, red: Redactor, cfg: dict, pf_cfg: dict) -> tuple[list[Finding], dict]:
    findings: list[Finding] = []
    meta: dict = {"jobs": [], "intake": {}}
    groups: dict[str, list[Path]] = defaultdict(list)
    for f in _files(paths, ("log", "intake", "doclist", "jobs")):
        groups[kind if kind != "auto" else detect(f)].append(f)
    for f in groups.get("log", []):
        fs, job = scan_log(f, red, cfg)
        findings += fs
        meta["jobs"].append(job)
    if groups.get("intake"):
        fs, meta["intake"] = scan_intake(groups["intake"], red, cfg, pf_cfg)
        findings += fs
    for f in groups.get("doclist", []):
        findings += scan_doclist(f, None, cfg)[0]
    if groups.get("jobs"):
        findings += scan_jobs([str(x) for x in groups["jobs"]], cfg)
    correlate(findings, meta["intake"])
    return findings, meta


# --------------------------------------------------------------------------- clusters and the ledger

def cluster(findings: list[Finding], max_subjects: int = 8) -> dict[str, dict]:
    out: dict[str, dict] = {}
    for f in findings:
        c = out.setdefault(f.fp, {"fp": f.fp, "check": f.check, "severity": f.severity, "layer": f.layer,
                                  "title": f.title, "hint": f.hint, "source": f.source, "count": 0,
                                  "subjects": [], "evidence": [], "detail": f.detail, "first_ts": f.ts, "last_ts": f.ts,
                                  "templates": []})
        if f.template and f.template not in c["templates"]:
            c["templates"].append(f.template)
        c["count"] += 1
        if SEVERITIES.index(f.severity) > SEVERITIES.index(c["severity"]):
            c["severity"] = f.severity
        if f.layer != c["layer"] and f.layer == "data":
            c["layer"], c["detail"] = f.layer, f.detail
        if f.subject and f.subject not in c["subjects"] and len(c["subjects"]) < max_subjects:
            c["subjects"].append(f.subject)
        if f.evidence and len(c["evidence"]) < 3 and f.evidence not in c["evidence"]:
            c["evidence"].append(f.evidence)
        if f.ts:
            c["first_ts"] = min(c["first_ts"] or f.ts, f.ts)
            c["last_ts"] = max(c["last_ts"] or f.ts, f.ts)
    for c in out.values():
        c["subjects_total"] = len({f.subject for f in findings if f.fp == c["fp"] and f.subject})
    return out


def _order(c: dict) -> tuple:
    return (-SEVERITIES.index(c["severity"]), LAYERS.index(c["layer"]) if c["layer"] in LAYERS else 99, c["check"])


class Ledger:
    def __init__(self, root: Path):
        self.root = root
        self.path = root / "ledger.json"
        self.data = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else \
            {"clusters": {}, "files": {}, "doclist": {}, "runs": 0}

    def save(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(self.path)

    def changed(self, files: list[Path], full: bool) -> list[Path]:
        out = []
        for f in files:
            st = f.stat()
            sig = f"{st.st_size}:{int(st.st_mtime)}"
            if full or self.data["files"].get(str(f)) != sig:
                out.append(f)
            self.data["files"][str(f)] = sig
        return out

    def merge(self, clusters: dict[str, dict], scanned_sources: set[str], now: str, resolve_after: int) -> dict:
        led = self.data["clusters"]
        self.data["runs"] += 1
        delta = {"new": [], "regressed": [], "grew": [], "resolved": [], "open": []}
        for fp, c in clusters.items():
            old = led.get(fp)
            if old is None:
                led[fp] = {**c, "status": "new", "first_seen": now, "last_seen": now, "runs_seen": 1,
                           "quiet_runs": 0, "total": c["count"], "note": ""}
                delta["new"].append(fp)
                continue
            was = old["status"]
            subjects = old.get("subjects", [])
            for s in c["subjects"]:
                if s not in subjects and len(subjects) < 20:
                    subjects.append(s)
            old.update({k: c[k] for k in ("severity", "layer", "title", "hint", "detail", "last_ts")})
            old["templates"] = sorted(set(old.get("templates", [])) | set(c.get("templates", [])))
            old.update({"subjects": subjects, "last_seen": now, "runs_seen": old["runs_seen"] + 1, "quiet_runs": 0,
                        "total": old["total"] + c["count"], "count": c["count"]})
            if was == "resolved":
                old["status"] = "regressed"
                delta["regressed"].append(fp)
            elif was in ("new", "regressed"):
                old["status"] = "open"
            if old["status"] != "acked" and c["count"] > 2 * max(old.get("count_prev", c["count"]), 1):
                delta["grew"].append(fp)
            old["count_prev"] = c["count"]
        for fp, old in led.items():
            if fp in clusters or old["status"] == "resolved":
                continue
            if old.get("source") in scanned_sources:
                old["quiet_runs"] = old.get("quiet_runs", 0) + 1
                if old["quiet_runs"] >= resolve_after and old["status"] != "acked":
                    old["status"] = "resolved"
                    old["resolved_at"] = now
                    delta["resolved"].append(fp)
        delta["open"] = [fp for fp, c in led.items() if c["status"] in ("new", "open", "regressed")]
        return delta

    def ack(self, fp: str, note: str, undo: bool = False) -> dict:
        hits = [k for k in self.data["clusters"] if k.startswith(fp)]
        if len(hits) != 1:
            raise ValueError(f"{fp!r} matches {len(hits)} clusters; give more of the fingerprint (dgh watch status)")
        c = self.data["clusters"][hits[0]]
        if undo:
            c["status"], c["note"] = "open", ""
        else:
            if not note.strip():
                raise ValueError("ack needs --note: who accepted it and why (approved difference, owned by ...)")
            c["status"], c["note"] = "acked", note.strip()
        return c


# --------------------------------------------------------------------------- run, digest, ticket

def run(ws_root: Path, cfg: dict, pf_cfg: dict, red: Redactor, full: bool = False,
        now: dt.datetime | None = None) -> dict:
    now = now or dt.datetime.now()
    stamp = now.strftime("%Y-%m-%d %H:%M")
    src = cfg.get("sources", {})
    if not src:
        raise ValueError("watch.toml has no [sources]; add at least one of batch_logs, server_logs, intake, "
                         "jobhistory, doclist or [sources.pfish]")
    led = Ledger(ws_root / STATE_DIR)
    findings: list[Finding] = []
    scanned: set[str] = set()
    jobs, intake_stats, missing = [], {}, []

    def paths(key):
        out = []
        for p in src.get(key, []):
            q = _resolve(cfg, p)
            if q.exists():
                out.append(q)
            else:
                missing.append(str(q))
        return out

    logs = led.changed(_files(paths("batch_logs") + paths("server_logs"), ("log",)), full)
    for f in logs:
        fs, job = scan_log(f, red, cfg)
        findings += fs
        jobs.append(job)
    if logs:
        scanned.add("log")
    xml = led.changed(_files(paths("intake"), ("intake",)), full)
    if xml:
        fs, intake_stats = scan_intake(xml, red, cfg, pf_cfg)
        findings += fs
        scanned.add("intake")
    if intake_stats:
        led.data["presence"] = intake_stats
    correlate(findings, intake_stats or led.data.get("presence", {}))
    jh = paths("jobhistory")
    if jh and led.changed(_files(jh, ("jobs",)), full):
        findings += scan_jobs([str(x) for x in jh], cfg)
        scanned.add("jobs")
    dl = paths("doclist")
    if dl and led.changed(dl, full):
        fs, snap = scan_doclist(dl[-1], led.data.get("doclist") or None, cfg)
        findings += fs
        led.data["doclist"] = snap
        scanned.add("doclist")
    if src.get("pfish"):
        pf = {k: str(_resolve(cfg, v)) if k in ("input", "archive", "output") else v for k, v in src["pfish"].items()}
        findings += scan_pfish(pf, cfg)
        scanned.add("pfish")

    w = cfg["watch"]
    clusters = cluster(findings, int(w.get("max_subjects", 8)))
    delta = led.merge(clusters, scanned, stamp, int(w.get("resolve_after", 2)))
    led.save()
    rep = {"at": stamp, "files_scanned": len(logs) + len(xml), "findings": len(findings), "clusters": len(clusters),
           "delta": delta, "jobs": jobs, "missing_sources": missing, "stable_tokens": red.stable,
           "fail_on": w.get("fail_on", "error")}
    out = ws_root / STATE_DIR / "digests"
    out.mkdir(parents=True, exist_ok=True)
    md = digest(led, rep)
    name = f"digest-{now:%Y%m%d-%H%M%S}"
    k = 1
    while (out / f"{name}.md").exists():
        k += 1
        name = f"digest-{now:%Y%m%d-%H%M%S}-{k}"
    (out / f"{name}.md").write_text(md, encoding="utf-8")
    (out / "latest.md").write_text(md, encoding="utf-8")
    with (ws_root / STATE_DIR / "runs.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({k: rep[k] for k in ("at", "files_scanned", "findings", "clusters")} |
                            {k: len(v) for k, v in delta.items()}) + "\n")
    rep["digest"] = str(out / f"{name}.md")
    return rep


def should_fail(led: Ledger, delta: dict, fail_on: str) -> bool:
    lvl = SEVERITIES.index(fail_on) if fail_on in SEVERITIES else 2
    return any(SEVERITIES.index(led.data["clusters"][fp]["severity"]) >= lvl
               for fp in delta["new"] + delta["regressed"])


def _line(c: dict) -> str:
    subj = ", ".join(c.get("subjects", [])[:5])
    more = c.get("subjects_total", len(c.get("subjects", []))) - min(5, len(c.get("subjects", [])))
    s = f"- **{c['title']}** `{c['fp']}` {c['severity']}, {c['layer']}, x{c['count']}"
    if c.get("templates"):
        s += f" · templates {', '.join(c['templates'][:6])}"
    if subj:
        s += f" · {subj}" + (f" +{more}" if more > 0 else "")
    if c.get("detail"):
        s += f"\n  {c['detail'][:200]}"
    if c.get("evidence"):
        s += f"\n  evidence: {', '.join(c['evidence'])}"
    if c.get("hint"):
        s += f"\n  next: {c['hint']}"
    return s


def digest(led: Ledger, rep: dict) -> str:
    cl = led.data["clusters"]
    d = rep["delta"]
    acked = [c for c in cl.values() if c["status"] == "acked"]
    head = (f"{len(d['new'])} new, {len(d['regressed'])} back, {len(d['grew'])} growing, "
            f"{len(d['open'])} open, {len(acked)} acked, {len(d['resolved'])} resolved")
    lines = [f"# dgh watch digest {rep['at']}", "", f"**{head}**  ({rep['files_scanned']} new or changed file(s), "
             f"{rep['findings']} findings in {rep['clusters']} clusters)", ""]
    if not rep["stable_tokens"]:
        lines += ["> DGH_MASK_SALT is not set: document tokens are per-run ordinals and will not match "
                  "between runs.", ""]
    if rep["missing_sources"]:
        lines += ["> Sources not found (share not mounted?): " + ", ".join(rep["missing_sources"]), ""]
    info_new = []
    for label, key in (("New", "new"), ("Back after being resolved", "regressed"), ("Growing", "grew")):
        fps = sorted(d[key], key=lambda k: _order(cl[k]))
        loud = [fp for fp in fps if cl[fp]["severity"] != "info"]
        info_new += [fp for fp in fps if cl[fp]["severity"] == "info"]
        if loud:
            lines += [f"## {label}", ""] + [_line(cl[fp]) for fp in loud] + [""]
    if info_new:
        lines += ["## New or changed, info only", ""] + [f"- {cl[fp]['title']} `{fp}` ({cl[fp]['layer']}) "
                                                       f"{cl[fp].get('detail', '')[:120]}" for fp in info_new] + [""]
    still = [fp for fp in d["open"] if fp not in d["new"] + d["regressed"] + d["grew"]]
    quiet = [fp for fp in still if cl[fp]["severity"] == "info"]
    still = [fp for fp in still if fp not in quiet]
    if still:
        lines += ["## Still open", ""] + [f"- {cl[fp]['title']} `{fp}` {cl[fp]['severity']}, {cl[fp]['layer']}, seen in "
                                         f"{cl[fp]['runs_seen']} run(s) since {cl[fp]['first_seen']}"
                                         for fp in sorted(still, key=lambda k: _order(cl[k]))] + [""]
    if quiet:
        lines += [f"({len(quiet)} info-level cluster(s) still open: dgh watch status)", ""]
    if d["resolved"]:
        lines += ["## Quiet now (resolved)", ""] + [f"- {cl[fp]['title']} `{fp}`" for fp in d["resolved"]] + [""]
    for j in [j for j in rep["jobs"] if j["errlevel"] is not None or j["documents"]]:
        st = Counter(j["documents"].values())
        lines.append(f"- job log {j['file']}: server {j['server'] or '?'}, output profile {j['output_profile'] or '?'}, "
                     f"exit level {j['errlevel'] if j['errlevel'] is not None else '?'}, "
                     f"templates {', '.join(j.get('templates', {})) or '?'}, "
                     f"{(j['ms'] or 0) / 1000:.1f}s, documents {dict(st) or '-'}")
    lines += ["", "Ack a known cause: `dgh watch ack FP --note \"...\"`. Ticket text: `dgh watch ticket FP`.", ""]
    return "\n".join(lines)


def ticket(c: dict, env: str = "DEV") -> str:
    """Ticket-ready record in the project's defect format. Facts come from the ledger; the rest is marked."""
    subj = ", ".join(c.get("subjects", [])[:10]) or "n/a"
    return "\n".join([
        f"**{c['title']}** (dgh watch `{c['fp']}`, {c['check']})", "",
        f"- **Status**: Investigating (detected by dgh watch, not yet reproduced by hand)",
        f"- **Impact**: {c.get('total', c['count'])} occurrence(s) over {c.get('runs_seen', 1)} run(s); "
        f"subjects (redacted): {subj}; templates: {', '.join(c.get('templates', [])) or 'confirm'}",
        f"- **Reproduction**: {env}; evidence {', '.join(c.get('evidence', [])) or 'n/a'}; first seen "
        f"{c.get('first_seen', c.get('first_ts', ''))}, event time {c.get('first_ts', '')} to {c.get('last_ts', '')} "
        "(timezone as written in the log: confirm). Template version: confirm.",
        "- **Expected behavior and baseline**: confirm against the approved 4.6 output or reviewer-approved expectation.",
        f"- **Actual behavior and evidence**: {c.get('detail', '')[:400]}",
        f"- **First divergent layer**: {c['layer']} (inferred from the signature{'; correlated with intake data' if 'intake record' in c.get('detail', '') else ''})",
        f"- **Cause or hypothesis**: inferred: {c['title']}",
        f"- **Next discriminating check**: {c.get('hint') or 'confirm'}",
        "- **Smallest proposed fix and rollback**: to be proposed after the check above.",
        "- **Retest scope**: the failing subjects above, one nearby passing control, other templates sharing the asset.",
        "- **Owner and disposition**: open question.", ""])


# --------------------------------------------------------------------------- command line

def _ws_and_cfg(a):
    from . import commands
    ws = commands._ws(a)
    path = Path(a.config) if getattr(a, "config", None) else ws.root / "watch.toml"
    if getattr(a, "config", None) and not path.exists():
        raise FileNotFoundError(f"{path} not found")
    return ws, load_config(path), commands._cfg(a, ws)


def _show(clusters: list[dict], as_json: bool) -> None:
    if as_json:
        print(json.dumps(clusters, indent=2, default=str))
        return
    for c in clusters:
        st = c.get("status", "")
        print(f"{c['fp']}  {st:<9} {c['severity']:<7} {c['layer']:<11} x{c['count']:<5} {c['title']}"
              + (f"  [{', '.join(c['templates'][:3])}]" if c.get("templates") else "")
              + (f"  ({c['note']})" if c.get("note") else ""))


def cmd_scan(a) -> int:
    ws_cfg = _ws_and_cfg(a) if not a.no_ws else (None, load_config(Path(a.config) if a.config else None), {})
    _, cfg, pf_cfg = ws_cfg
    red = Redactor()
    findings, meta = scan([Path(p) for p in a.paths], a.kind, red, cfg, pf_cfg)
    cl = sorted(cluster(findings, int(cfg["watch"].get("max_subjects", 8))).values(), key=_order)
    _show(cl, a.json)
    if not a.json:
        for j in meta["jobs"]:
            if j["errlevel"] is None and not j["documents"]:
                continue
            st = Counter(j["documents"].values())
            print(f"job log {j['file']}: exit level {j['errlevel']}, templates {', '.join(j['templates']) or '?'}, "
                  f"documents {dict(st) or '-'}")
        print(f"{len(findings)} finding(s) in {len(cl)} cluster(s)"
              + ("" if red.stable else "  (DGH_MASK_SALT not set: document tokens are per-run ordinals)"))
    lvl = SEVERITIES.index(a.fail_on)
    return 1 if any(SEVERITIES.index(c["severity"]) >= lvl for c in cl) else 0


def cmd_run(a) -> int:
    import time
    from . import progress
    ws, cfg, pf_cfg = _ws_and_cfg(a)
    if a.fail_on:
        cfg["watch"]["fail_on"] = a.fail_on
    interval = a.interval if a.interval is not None else int(cfg["watch"].get("interval_minutes", 0))
    rc = 0
    while True:
        rep = run(ws.root, cfg, pf_cfg, Redactor(), full=a.full)
        led = Ledger(ws.root / STATE_DIR)
        rc = 1 if should_fail(led, rep["delta"], cfg["watch"]["fail_on"]) else 0
        d = rep["delta"]
        line = (f"watch {rep['at']}: {len(d['new'])} new, {len(d['regressed'])} back, {len(d['grew'])} growing, "
                f"{len(d['open'])} open, {len(d['resolved'])} resolved; {rep['files_scanned']} file(s)")
        if a.json:
            print(json.dumps(rep, indent=2, default=str))
        else:
            print(line)
            for fp in sorted(d["new"] + d["regressed"], key=lambda k: _order(led.data["clusters"][k])):
                c = led.data["clusters"][fp]
                print(f"  {'NEW ' if fp in d['new'] else 'BACK'} {fp} {c['severity']:<7} {c['layer']:<11} {c['title']}")
            for m in rep["missing_sources"]:
                print(f"  source not found: {m}")
            print(f"  digest: {rep['digest']}")
        progress.try_log(ws, line, kind="run")
        if not interval:
            return rc
        try:
            time.sleep(interval * 60)
        except KeyboardInterrupt:
            return rc


def cmd_status(a) -> int:
    from . import commands
    ws = commands._ws(a)
    led = Ledger(ws.root / STATE_DIR)
    cl = [c for c in led.data["clusters"].values() if a.all or c["status"] not in ("resolved",)]
    if not a.all:
        cl = [c for c in cl if a.acked or c["status"] != "acked"]
    _show(sorted(cl, key=_order), a.json)
    if not a.json:
        st = Counter(c["status"] for c in led.data["clusters"].values())
        print(f"{led.data['runs']} run(s); " + ", ".join(f"{v} {k}" for k, v in sorted(st.items())) if st
              else "no runs yet: dgh watch run")
    return 0


def cmd_ack(a) -> int:
    from . import commands, progress
    ws = commands._ws(a)
    led = Ledger(ws.root / STATE_DIR)
    c = led.ack(a.fp, a.note or "", a.undo)
    led.save()
    print(f"{c['fp']} {c['status']}: {c['title']}" + (f" ({c['note']})" if c["note"] else ""))
    progress.try_log(ws, f"watch {'unack' if a.undo else 'ack'} {c['fp']} {c['title']}: {c['note']}", kind="decision")
    return 0


def cmd_ticket(a) -> int:
    from . import commands
    ws = commands._ws(a)
    led = Ledger(ws.root / STATE_DIR)
    hits = [c for k, c in led.data["clusters"].items() if k.startswith(a.fp)]
    if len(hits) != 1:
        raise ValueError(f"{a.fp!r} matches {len(hits)} clusters (dgh watch status --all)")
    text = ticket(hits[0], a.env)
    if a.out:
        out = Path(a.out)
        if out.exists():
            raise FileExistsError(f"{out} exists; pick a new name")
        out.write_text(text, encoding="utf-8")
        print(f"wrote {out}")
    else:
        print(text)
    return 0


def register(sub) -> None:
    w = sub.add_parser("watch", help="continuous defect detection: logs, intake, job history, document list "
                       "(read-only; ledger of new vs known causes)").add_subparsers(dest="wcmd", required=True)

    def common(x):
        x.add_argument("--config", help="watch.toml (default: <workspace>/watch.toml)")
        x.add_argument("--json", action="store_true")
    s = w.add_parser("scan", help="one-off findings for files or folders, clustered by cause (no ledger)")
    s.add_argument("paths", nargs="+", help="batch/server logs, intake XML, job-history CSV, document-list CSV")
    s.add_argument("--kind", default="auto", choices=["auto", "log", "intake", "jobs", "doclist"])
    s.add_argument("--fail-on", default="error", choices=SEVERITIES)
    s.add_argument("--no-ws", action="store_true", help="ignore the workspace (no pre-flight config)")
    common(s)
    s.set_defaults(fn=cmd_scan)
    s = w.add_parser("run", help="scan every source in watch.toml incrementally; ledger + digest; "
                     "exit 1 on new or returning clusters at --fail-on")
    s.add_argument("--full", action="store_true", help="rescan every file, not only new or changed ones")
    s.add_argument("--interval", type=int, help="repeat every N minutes until Ctrl+C (0 = once)")
    s.add_argument("--fail-on", choices=SEVERITIES)
    common(s)
    s.set_defaults(fn=cmd_run)
    s = w.add_parser("status", help="clusters in the ledger")
    s.add_argument("--all", action="store_true", help="include acked and resolved")
    s.add_argument("--acked", action="store_true", help="include acked")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_status)
    s = w.add_parser("ack", help="accept a known cause so it stops alerting (stays in status --all)")
    s.add_argument("fp", help="cluster fingerprint (a unique prefix is enough)")
    s.add_argument("--note", help="who accepted it and why")
    s.add_argument("--undo", action="store_true")
    s.set_defaults(fn=cmd_ack)
    s = w.add_parser("ticket", help="ticket-ready defect record for one cluster (never filed automatically)")
    s.add_argument("fp")
    s.add_argument("--env", default="DEV")
    s.add_argument("--out", help="write to a new file instead of printing")
    s.set_defaults(fn=cmd_ticket)
