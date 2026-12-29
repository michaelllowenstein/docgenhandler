"""Field mapping for the migration path: 4.6-era data paths to the 23.4 shape.

A mapping spec is a CSV anyone can edit in Excel:

  source,target,transform,required,notes
  /Print_Requests/Print_Request/Header/Policy_Number,/Doc/Policy/Number,trim,yes,CORE-592
  /Print_Requests/Print_Request/Calculated/Scanline,/Doc/Print/Scanline,maxlen:50,yes,CORE-731

`source` is an XPath 1.0 location (absolute, or relative to the record when record_xpath is
used). `target` is a simple slash path that is created on output; a trailing `/@name`
writes an attribute. Repeating groups: mark the repeating step with `[]` in both columns,
e.g. `/R/Policy_Tables/Policy_Table[]/Plan_Code` -> `/Doc/Tables/Row[]/Plan`. Each source
instance writes one target instance, in order, and a field absent from one instance stays
absent in that instance only. `scaffold` adds the markers for you. Transforms chain with `|`:
  trim, upper, lower, digits, default:VALUE, maxlen:N (flag, do not cut), truncate:N,
  money:PLACES, date:IN_FMT>OUT_FMT, map:A=1;B=2, const:VALUE

Commands
  scaffold  write a starter spec from a sample's leaf paths (target = source)
  apply     build target XML from a source document with the spec; report every issue
  coverage  across a corpus: which spec sources are missing, which source leaves are unmapped
"""
from __future__ import annotations

import csv
import datetime as dt
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path

from lxml import etree

from .preflight import secure_parser

COLS = ["source", "target", "transform", "required", "notes"]


def read_spec(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(fh)]
    for i, r in enumerate(rows, 2):
        if not r.get("source") and not r.get("transform", "").startswith("const:"):
            raise ValueError(f"{path}:{i}: source is empty")
        if not r.get("target", "").startswith("/"):
            raise ValueError(f"{path}:{i}: target must start with '/'")
    return rows


def _repeats(el: etree._Element) -> bool:
    parent = el.getparent()
    return parent is not None and len(parent.findall(el.tag)) > 1


def leaf_paths(tree: etree._ElementTree, mark_repeats: bool = False) -> list[str]:
    """Distinct leaf paths. With mark_repeats, the outermost repeating step carries `[]`."""
    repeating: set[str] = set()
    if mark_repeats:
        for el in tree.getroot().iter():
            if isinstance(el.tag, str) and _repeats(el):
                repeating.add(re.sub(r"\[\d+\]", "", tree.getpath(el)))
    out, seen = [], set()
    for el in tree.getroot().iter():
        if not isinstance(el.tag, str) or len(el):
            continue
        p = re.sub(r"\[\d+\]", "", tree.getpath(el))
        if mark_repeats:
            parts = p.split("/")
            for i in range(2, len(parts) + 1):
                if "/".join(parts[:i]) in repeating:
                    parts[i - 1] += "[]"
                    break
            p = "/".join(parts)
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def scaffold(sample: Path, out: Path) -> int:
    tree = etree.parse(str(sample), secure_parser())
    paths = leaf_paths(tree, mark_repeats=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS)
        w.writeheader()
        for p in paths:
            w.writerow({"source": p, "target": p, "transform": "", "required": "", "notes": ""})
    return len(paths)


def apply_transform(value: str | None, spec: str) -> tuple[str | None, list[str]]:
    issues: list[str] = []
    for step in [s for s in spec.split("|") if s.strip()] if spec else []:
        name, _, arg = step.strip().partition(":")
        if name == "const":
            value = arg
        elif value is None:
            if name == "default":
                value = arg
            continue
        elif name == "trim":
            value = value.strip()
        elif name == "upper":
            value = value.upper()
        elif name == "lower":
            value = value.lower()
        elif name == "digits":
            value = re.sub(r"\D", "", value)
        elif name == "default":
            value = value if value.strip() else arg
        elif name == "maxlen":
            if len(value) > int(arg):
                issues.append(f"length {len(value)} > {arg}")
        elif name == "truncate":
            value = value[: int(arg)]
        elif name == "money":
            try:
                q = Decimal(1).scaleb(-int(arg or 2))
                value = format(Decimal(value.strip() or "0").quantize(q, rounding=ROUND_HALF_UP), "f")
            except InvalidOperation:
                issues.append(f"not a number: {value!r}")
        elif name == "date":
            fin, _, fout = arg.partition(">")
            try:
                value = dt.datetime.strptime(value.strip(), fin).strftime(fout)
            except ValueError:
                issues.append(f"date {value!r} does not match {fin}")
        elif name == "map":
            table = dict(p.split("=", 1) for p in arg.split(";") if "=" in p)
            if value in table:
                value = table[value]
            else:
                issues.append(f"value {value!r} not in map")
        else:
            raise ValueError(f"unknown transform {name!r}")
    return value, issues


def _ensure(root: etree._Element | None, path: str, doc: list, index: int = 0) -> etree._Element:
    """Find or create `path`. A `name[]` step selects (creating as needed) instance `index`."""
    parts = [p for p in path.split("/") if p]
    if doc[0] is None:
        doc[0] = etree.Element(parts[0])
    node = doc[0]
    if node.tag != parts[0]:
        raise ValueError(f"target {path} does not start at root <{node.tag}>")
    for part in parts[1:]:
        if part.endswith("[]"):
            name = part[:-2]
            same = node.findall(name)
            while len(same) <= index:
                same.append(etree.SubElement(node, name))
            node = same[index]
            continue
        child = node.find(part)
        node = child if child is not None else etree.SubElement(node, part)
    return node


def _text(found) -> list[str | None]:
    if isinstance(found, list):
        return [("".join(f.itertext()) if isinstance(f, etree._Element) else str(f)) for f in found] or [None]
    return [str(found)]


def apply(spec: list[dict], source: etree._ElementTree) -> tuple[etree._ElementTree, list[dict]]:
    doc: list = [None]
    issues: list[dict] = []

    def put(row: dict, raw: str | None, index: int = 0, where: str = "") -> None:
        value, probs = apply_transform(raw, row.get("transform", ""))
        for p in probs:
            issues.append({"source": row["source"] + where, "target": row["target"], "issue": p})
        if value is None:
            if row.get("required", "").lower() in ("yes", "y", "true", "1"):
                issues.append({"source": row["source"] + where, "target": row["target"],
                               "issue": "required source missing"})
            return
        tgt = row["target"]
        if "/@" in tgt:
            el_path, attr = tgt.rsplit("/@", 1)
            _ensure(doc[0], el_path, doc, index).set(attr, value)
        else:
            _ensure(doc[0], tgt, doc, index).text = value

    for row in spec:
        src = row["source"]
        if not src:
            put(row, None)
            continue
        if "[]" in src:
            group, _, rel = src.partition("[]")
            if "[]" not in row["target"]:
                issues.append({"source": src, "target": row["target"],
                               "issue": "repeating source needs a [] step in the target"})
                continue
            try:
                instances = source.xpath(group)
                for i, inst in enumerate(instances):
                    vals = _text(inst.xpath("." + rel)) if rel else _text([inst])
                    put(row, vals[0], i, f" (instance {i + 1})")
            except etree.XPathError as e:
                issues.append({"source": src, "issue": f"bad XPath: {e}"})
            continue
        try:
            values = _text(source.xpath(src))
        except etree.XPathError as e:
            issues.append({"source": src, "issue": f"bad XPath: {e}"})
            continue
        if len(values) > 1:
            issues.append({"source": src, "issue": f"{len(values)} matches; first used (mark the repeating step with [])"})
        put(row, values[0])
    if doc[0] is None:
        doc[0] = etree.Element("empty")
    return etree.ElementTree(doc[0]), issues


def coverage(spec: list[dict], files: list[Path]) -> dict:
    sources = [r["source"] for r in spec if r["source"]]
    missing = {s: 0 for s in sources}
    unmapped: dict[str, int] = {}
    mapped_norm = {re.sub(r"\[\d*\]", "", s) for s in sources}
    n = 0
    for f in files:
        try:
            tree = etree.parse(str(f), secure_parser())
        except etree.XMLSyntaxError:
            continue
        n += 1
        for s in sources:
            try:
                r = tree.xpath(s.replace("[]", ""))
            except etree.XPathError:
                missing[s] += 1
                continue
            if r in ([], "", None):
                missing[s] += 1
        for p in leaf_paths(tree):
            if p not in mapped_norm:
                unmapped[p] = unmapped.get(p, 0) + 1
    return {"files": n, "spec_rows": len(spec),
            "missing_sources": {k: v for k, v in missing.items() if v},
            "unmapped_leaves": dict(sorted(unmapped.items())),
            "mapped_ratio": round(1 - len(unmapped) / max(len(unmapped) + len(mapped_norm), 1), 3)}
