"""Batch composition: many records through one package into an export tree.

Output layout matches what `docgen manifest` and `dgh compare` expect:
  OUT/<TEMPLATE_ID>/<record_id>.txt | .html | .xml
  OUT/.rejects.csv  records that broke a rule, with the reason (hidden, so parity tools skip it)
  OUT/.complete     count of composed records (written last)
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from lxml import etree

from .. import xmlkit
from . import engine
from .model import Package

SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")


def records_from(source: Path, id_field: str = "id") -> list[tuple[str, etree._ElementTree]]:
    """A folder of XML files (id = file stem) or one CSV (one record per row, id column)."""
    out = []
    if source.is_dir():
        for p in sorted(source.glob("*.xml")):
            out.append((p.stem, xmlkit.parse(p)))
    elif source.suffix.lower() == ".csv":
        with source.open(encoding="utf-8-sig", newline="") as fh:
            for n, row in enumerate(csv.DictReader(fh), start=2):
                rid = (row.get(id_field) or "").strip()
                if not rid:
                    raise ValueError(f"{source} row {n}: empty '{id_field}'")
                rec = etree.Element("record")
                for key, value in row.items():
                    # a/b/c column names build nested elements: claim/id -> <claim><id>
                    parent = rec
                    parts = [p for p in key.strip().split("/") if p]
                    for part in parts[:-1]:
                        found = parent.find(part)
                        parent = found if found is not None else etree.SubElement(parent, part)
                    etree.SubElement(parent, parts[-1]).text = value or ""
                out.append((rid, etree.ElementTree(rec)))
    else:
        raise ValueError("records must be a folder of .xml files or a .csv file")
    if not out:
        raise ValueError(f"no records in {source}")
    ids = [r for r, _ in out]
    bad = [r for r in ids if not SAFE_ID.fullmatch(r)]
    if bad:
        raise ValueError(f"record ids must match {SAFE_ID.pattern}: {bad[:5]}")
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate record ids")
    return out


def compose(pkg: Package, records: list[tuple[str, etree._ElementTree]], out: Path,
            formats: tuple[str, ...] = ("txt", "html", "xml")) -> dict:
    if out.exists():
        raise FileExistsError(f"output exists: {out}")
    target = out / pkg.id
    target.mkdir(parents=True)
    composed, rejects = 0, []
    for rid, record in records:
        try:
            draft = engine.assemble(pkg, record)
        except engine.AssembleError as err:
            rejects.append({"record": rid, "reason": str(err)})
            continue
        if "txt" in formats:
            (target / f"{rid}.txt").write_text(engine.render_text(draft), encoding="utf-8")
        if "html" in formats:
            (target / f"{rid}.html").write_text(engine.render_html(draft), encoding="utf-8")
        if "xml" in formats:
            (target / f"{rid}.xml").write_bytes(engine.draft_bytes(draft))
        composed += 1
    with (out / ".rejects.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["record", "reason"])
        w.writeheader()
        w.writerows(rejects)
    (out / ".complete").write_text(f"{composed}\n")
    return {"template": pkg.ref, "records": len(records), "composed": composed, "rejected": len(rejects),
            "rejects": rejects, "out": str(out)}
