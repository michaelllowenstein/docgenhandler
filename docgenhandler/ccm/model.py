"""Template packages: load, validate and describe.

A package is one XML file (namespace urn:docgenplus:ccm:1) holding approved
content blocks, ordered sections and review routes:

  <template xmlns="urn:docgenplus:ccm:1" id="CLAIM_ACK" version="3">
    <block id="letterhead" version="2"><p>Example Life</p></block>
    <block id="ack" version="4"><p>Claim <field select="/record/claim/id"/> received.</p></block>
    <section id="header" type="locked" block="letterhead"/>
    <section id="greeting" type="field" select="concat('Dear ', /record/holder/name, ',')"/>
    <section id="body" type="choice" min="1" max="2">
      <option block="ack"/>
      <option block="ny" when="/record/policy/state = 'NY'"/>
    </section>
    <section id="note" type="editable" max-chars="1200"/>
    <route to="compliance" when="/document/section[@id='note'][normalize-space()]"/>
  </template>

Section types: locked (a block, optionally conditional), field (one XPath
string), choice (pick min..max options whose rules hold), editable (free text).
Rules and fields are XPath 1.0 over the record; routes are XPath over the
assembled draft.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from lxml import etree

from .. import xmlkit

NS = "urn:docgenplus:ccm:1"
Q = f"{{{NS}}}"
SECTION_TYPES = ("locked", "field", "choice", "editable")
FORMATS = ("money", "date", "upper", "")


class PackageError(ValueError):
    pass


@dataclass
class Option:
    block: str
    when: str | None


@dataclass
class Section:
    id: str
    type: str
    block: str | None = None
    select: str | None = None
    when: str | None = None
    min: int = 0
    max: int = 1
    max_chars: int = 2000
    format: str = ""
    options: list[Option] = field(default_factory=list)
    line: int | None = None


@dataclass
class Route:
    to: str
    when: str


@dataclass
class Package:
    id: str
    version: str
    blocks: dict[str, etree._Element]
    block_versions: dict[str, str]
    sections: list[Section]
    routes: list[Route]
    sha256: str
    path: Path

    @property
    def ref(self) -> str:
        return f"{self.id}@{self.version}"

    def section(self, sid: str) -> Section:
        for s in self.sections:
            if s.id == sid:
                return s
        raise PackageError(f"No section '{sid}' in {self.ref}")


def _int(el: etree._Element, name: str, default: int) -> int:
    raw = el.get(name)
    if raw is None:
        return default
    if not raw.isdigit():
        raise PackageError(f"line {el.sourceline}: {name}='{raw}' is not a whole number")
    return int(raw)


def load(path: Path) -> Package:
    data = Path(path).read_bytes()
    try:
        root = etree.fromstring(data, xmlkit.safe_parser())
    except etree.XMLSyntaxError as err:
        raise PackageError(f"{path}: not well-formed: {err}") from err
    if root.tag != Q + "template":
        raise PackageError(f"{path}: root must be <template xmlns=\"{NS}\">")
    tid, version = root.get("id"), root.get("version")
    if not tid or not version:
        raise PackageError(f"{path}: template needs id and version")
    blocks, versions = {}, {}
    for b in root.iter(Q + "block"):
        bid = b.get("id")
        if not bid or bid in blocks:
            raise PackageError(f"line {b.sourceline}: block id missing or duplicated: {bid}")
        blocks[bid], versions[bid] = b, b.get("version", "1")
    sections, seen = [], set()
    for s in root.iter(Q + "section"):
        sid, stype = s.get("id"), s.get("type")
        if not sid or sid in seen:
            raise PackageError(f"line {s.sourceline}: section id missing or duplicated: {sid}")
        seen.add(sid)
        if stype not in SECTION_TYPES:
            raise PackageError(f"line {s.sourceline}: section '{sid}' type must be one of {SECTION_TYPES}")
        sec = Section(sid, stype, s.get("block"), s.get("select"), s.get("when"),
                      _int(s, "min", 0), _int(s, "max", 1), _int(s, "max-chars", 2000), s.get("format", ""),
                      line=s.sourceline)
        if sec.format not in FORMATS:
            raise PackageError(f"line {s.sourceline}: format must be one of {FORMATS}")
        if stype == "locked" and sec.block not in blocks:
            raise PackageError(f"line {s.sourceline}: locked section '{sid}' needs an existing block")
        if stype == "field" and not sec.select:
            raise PackageError(f"line {s.sourceline}: field section '{sid}' needs select")
        if stype == "choice":
            for o in s.iter(Q + "option"):
                if o.get("block") not in blocks:
                    raise PackageError(f"line {o.sourceline}: option block '{o.get('block')}' not defined")
                sec.options.append(Option(o.get("block"), o.get("when")))
            if not sec.options or sec.min > sec.max or sec.max > len(sec.options):
                raise PackageError(f"line {s.sourceline}: choice '{sid}' needs options and 0 <= min <= max <= options")
        sections.append(sec)
    if not sections:
        raise PackageError(f"{path}: no sections")
    routes = [Route(r.get("to", ""), r.get("when", "")) for r in root.iter(Q + "route")]
    if any(not r.to or not r.when for r in routes):
        raise PackageError(f"{path}: every route needs to= and when=")
    return Package(tid, version, blocks, versions, sections, routes, hashlib.sha256(data).hexdigest(), Path(path))


def expressions(pkg: Package) -> list[tuple[str, str, int | None]]:
    """Every XPath in the package as (where, expression, line)."""
    out = []
    for s in pkg.sections:
        for attr in ("select", "when"):
            if getattr(s, attr):
                out.append((f"section {s.id} @{attr}", getattr(s, attr), s.line))
        for o in s.options:
            if o.when:
                out.append((f"section {s.id} option {o.block} @when", o.when, s.line))
    for bid, b in pkg.blocks.items():
        for f in b.iter(Q + "field"):
            out.append((f"block {bid} field", f.get("select", ""), f.sourceline))
            if f.get("format", "") not in FORMATS:
                out.append((f"block {bid} field format", f"!format:{f.get('format')}", f.sourceline))
    for r in pkg.routes:
        out.append((f"route {r.to}", r.when, None))
    return out


def lint(path: Path) -> list[dict]:
    """Structural load plus compilation of every XPath. Empty list = clean."""
    try:
        pkg = load(path)
    except PackageError as err:
        return [{"where": str(path), "line": None, "problem": str(err)}]
    problems = []
    for where, expr, line in expressions(pkg):
        if expr.startswith("!format:"):
            problems.append({"where": where, "line": line, "problem": f"unknown format '{expr[8:]}', use {FORMATS}"})
            continue
        if not expr:
            problems.append({"where": where, "line": line, "problem": "empty expression"})
            continue
        try:
            etree.XPath(expr)
        except etree.XPathSyntaxError as err:
            problems.append({"where": where, "line": line, "problem": f"{expr!r}: {err}"})
    return problems


def describe(pkg: Package) -> dict:
    return {
        "template": pkg.ref, "sha256": pkg.sha256,
        "blocks": {b: v for b, v in pkg.block_versions.items()},
        "sections": [
            {"id": s.id, "type": s.type, **({"block": s.block} if s.block else {}),
             **({"select": s.select} if s.select else {}), **({"when": s.when} if s.when else {}),
             **({"min": s.min, "max": s.max, "options": [o.__dict__ for o in s.options]} if s.type == "choice" else {}),
             **({"max_chars": s.max_chars} if s.type == "editable" else {})}
            for s in pkg.sections],
        "routes": [r.__dict__ for r in pkg.routes],
    }
