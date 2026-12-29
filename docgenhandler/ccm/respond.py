"""Interactive correspondence: one case at a time, with review and an audit trail.

A case lives in STORE/<case_id>/:
  package.xml    the template package, copied and pinned when the case starts
  record.xml     the customer record snapshot
  journal.jsonl  append-only events; each line carries the SHA-256 of the previous line

State, choices and edits are never stored separately: they are rebuilt by
reading the journal, so the journal is the single source of truth.

States: draft -> submitted -> approved -> issued, plus returned-to-draft and cancelled.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .. import xmlkit
from . import engine, model

GENESIS = "0" * 64
TRANSITIONS = {
    "submit": {"draft"},
    "return": {"submitted"},
    "approve": {"submitted"},
    "issue": {"approved"},
    "cancel": {"draft", "submitted"},
    "choose": {"draft"},
    "edit": {"draft"},
}


class CaseError(ValueError):
    pass


@dataclass
class Case:
    id: str
    dir: Path
    package: model.Package
    record: etree._ElementTree
    state: str = "draft"
    author: str = ""
    choices: dict[str, list[str]] = field(default_factory=dict)
    edits: dict[str, str] = field(default_factory=dict)
    routes: list[str] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)

    def draft(self) -> etree._Element:
        return engine.assemble(self.package, self.record, self._choices(), self.edits)

    def _choices(self) -> dict[str, list[str]]:
        # sections the user has not touched get the batch default (eligible options up to max)
        return {s.id: self.choices.get(s.id, engine.eligible(s, self.record)[:s.max])
                for s in self.package.sections if s.type == "choice" and engine.holds(self.record, s.when)}


def _line_hash(line: str) -> str:
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def _append(case_dir: Path, event: dict) -> dict:
    journal = case_dir / "journal.jsonl"
    lines = journal.read_text(encoding="utf-8").splitlines() if journal.exists() else []
    event = {"seq": len(lines) + 1, "prev": _line_hash(lines[-1]) if lines else GENESIS, **event}
    with journal.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n")
    return event


def verify(case_dir: Path) -> list[str]:
    problems, prev = [], GENESIS
    journal = case_dir / "journal.jsonl"
    if not journal.exists():
        return ["journal missing"]
    for n, line in enumerate(journal.read_text(encoding="utf-8").splitlines(), start=1):
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            problems.append(f"line {n}: not JSON")
            prev = _line_hash(line)
            continue
        if ev.get("seq") != n:
            problems.append(f"line {n}: sequence {ev.get('seq')} out of order")
        if ev.get("prev") != prev:
            problems.append(f"line {n}: chain broken (previous line changed or removed)")
        prev = _line_hash(line)
    first = json.loads(journal.read_text(encoding="utf-8").splitlines()[0]) if not problems else None
    if first:
        for name, key in (("package.xml", "package_sha256"), ("record.xml", "record_sha256")):
            actual = hashlib.sha256((case_dir / name).read_bytes()).hexdigest()
            if actual != first.get(key):
                problems.append(f"{name} changed since the case was created")
        for ev in json.loads("[" + ",".join(journal.read_text(encoding="utf-8").splitlines()) + "]"):
            for rel, digest in ev.get("outputs", {}).items():
                p = Path(ev["out"]) / rel
                if not p.exists():
                    problems.append(f"issued file missing: {p}")
                elif hashlib.sha256(p.read_bytes()).hexdigest() != digest:
                    problems.append(f"issued file changed: {p}")
    return problems


def load(store: Path, case_id: str) -> Case:
    case_dir = store / case_id
    if not (case_dir / "journal.jsonl").exists():
        raise CaseError(f"no case {case_id} in {store}")
    broken = verify(case_dir)
    if broken:
        raise CaseError(f"case {case_id} failed verification: {broken[0]}")
    case = Case(case_id, case_dir, model.load(case_dir / "package.xml"), xmlkit.parse(case_dir / "record.xml"))
    for line in (case_dir / "journal.jsonl").read_text(encoding="utf-8").splitlines():
        ev = json.loads(line)
        case.events.append(ev)
        kind = ev["event"]
        if kind == "created":
            case.author = ev["actor"]
        elif kind == "chosen":
            case.choices[ev["section"]] = ev["options"]
        elif kind == "edited":
            case.edits[ev["section"]] = ev["text"]
        elif kind in ("submitted", "returned", "approved", "issued", "cancelled"):
            case.state = ev["state"]
            case.routes = ev.get("routes", case.routes)
    return case


def create(store: Path, package_path: Path, record_path: Path, actor: str) -> Case:
    pkg = model.load(package_path)
    record = xmlkit.parse(record_path)
    engine.assemble(pkg, record, None, {})   # refuse a record the package cannot render
    case_id = uuid.uuid4().hex[:12]
    case_dir = store / case_id
    case_dir.mkdir(parents=True)
    shutil.copyfile(package_path, case_dir / "package.xml")
    shutil.copyfile(record_path, case_dir / "record.xml")
    _append(case_dir, {"event": "created", "actor": actor, "template": pkg.ref,
                       "package_sha256": hashlib.sha256((case_dir / "package.xml").read_bytes()).hexdigest(),
                       "record_sha256": hashlib.sha256((case_dir / "record.xml").read_bytes()).hexdigest()})
    return load(store, case_id)


def _require(case: Case, action: str) -> None:
    if case.state not in TRANSITIONS[action]:
        raise CaseError(f"cannot {action} a case in state '{case.state}'")


def choose(case: Case, section: str, options: list[str], actor: str) -> None:
    _require(case, "choose")
    sec = case.package.section(section)
    if sec.type != "choice":
        raise CaseError(f"section '{section}' is {sec.type}; only choice sections take options")
    trial = dict(case._choices(), **{section: options})
    engine.assemble(case.package, case.record, trial, case.edits)   # raises if a rule forbids it
    _append(case.dir, {"event": "chosen", "actor": actor, "section": section, "options": options})


def edit(case: Case, section: str, text: str, actor: str) -> None:
    _require(case, "edit")
    sec = case.package.section(section)
    if sec.type != "editable":
        raise CaseError(f"section '{section}' is {sec.type} and cannot be edited")
    text = engine.clean_text(text, sec.max_chars)
    _append(case.dir, {"event": "edited", "actor": actor, "section": section, "text": text})


def submit(case: Case, actor: str) -> str:
    _require(case, "submit")
    needed = engine.routes(case.package, case.draft())
    state = "submitted" if needed else "approved"
    _append(case.dir, {"event": "submitted", "actor": actor, "state": state, "routes": needed})
    return state


def return_case(case: Case, actor: str, comment: str) -> None:
    _require(case, "return")
    _append(case.dir, {"event": "returned", "actor": actor, "state": "draft", "comment": comment})


def approve(case: Case, actor: str) -> None:
    _require(case, "approve")
    if actor == case.author:
        raise CaseError("the author cannot approve their own case")
    _append(case.dir, {"event": "approved", "actor": actor, "state": "approved", "routes": case.routes})


def cancel(case: Case, actor: str, reason: str) -> None:
    _require(case, "cancel")
    _append(case.dir, {"event": "cancelled", "actor": actor, "state": "cancelled", "reason": reason})


def write_outputs(draft: etree._Element, out: Path, template_id: str, name: str) -> dict[str, str]:
    target = out / template_id
    target.mkdir(parents=True, exist_ok=True)
    files = {f"{template_id}/{name}.txt": engine.render_text(draft).encode("utf-8"),
             f"{template_id}/{name}.html": engine.render_html(draft).encode("utf-8"),
             f"{template_id}/{name}.xml": engine.draft_bytes(draft)}
    for rel, data in files.items():
        p = out / rel
        if p.exists():
            raise FileExistsError(f"{p} exists; issue into a new run folder")
        p.write_bytes(data)
    return {rel: hashlib.sha256(data).hexdigest() for rel, data in files.items()}


def issue(case: Case, actor: str, out: Path) -> dict[str, str]:
    _require(case, "issue")
    outputs = write_outputs(case.draft(), out, case.package.id, case.id)
    _append(case.dir, {"event": "issued", "actor": actor, "state": "issued", "out": str(out.resolve()),
                       "outputs": outputs})
    return outputs


def replay(store: Path, package_path: Path, out: Path, only_issued: bool = True) -> dict:
    """Re-render recorded cases (their record, choices and edits) with another package version."""
    if out.exists():
        raise FileExistsError(f"output exists: {out}")
    pkg = model.load(package_path)
    done, failed = [], []
    for case_dir in sorted(p for p in store.iterdir() if (p / "journal.jsonl").exists()):
        case = load(store, case_dir.name)
        if case.package.id != pkg.id or (only_issued and case.state != "issued"):
            continue
        try:
            case.package = pkg
            write_outputs(case.draft(), out, pkg.id, case.id)
            done.append(case.id)
        except engine.AssembleError as err:
            failed.append({"case": case.id, "reason": str(err)})
    out.mkdir(parents=True, exist_ok=True)
    (out / ".complete").write_text(f"{len(done)}\n")
    return {"template": pkg.ref, "replayed": done, "failed": failed}


def show(case: Case) -> dict:
    sections = []
    for s in case.package.sections:
        if not engine.holds(case.record, s.when):
            continue
        entry = {"id": s.id, "type": s.type}
        if s.type == "choice":
            entry |= {"allowed": engine.eligible(s, case.record), "chosen": case._choices()[s.id],
                      "min": s.min, "max": s.max}
        if s.type == "editable":
            entry |= {"text": case.edits.get(s.id, ""), "max_chars": s.max_chars}
        sections.append(entry)
    return {"case": case.id, "template": case.package.ref, "state": case.state, "author": case.author,
            "routes": case.routes, "sections": sections, "events": len(case.events)}
