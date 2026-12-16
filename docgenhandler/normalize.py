"""Turn one JSON or CSV record into the XML contract a template expects.

Ported from xml-migrate/tools/normalize.py with its bugs fixed: explicit
UTF-8, numbers kept as their exact source text (so rounding is never
introduced here), optional target namespace, configurable field list.
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from lxml import etree


def load_record(path: Path) -> dict[str, str]:
    if path.suffix.lower() == ".json":
        # parse_float/parse_int=str keeps "123.40" as written instead of 123.4
        data = json.loads(path.read_text(encoding="utf-8-sig"), parse_float=str, parse_int=str)
        if not isinstance(data, dict):
            raise ValueError("Expected one JSON object")
    elif path.suffix.lower() == ".csv":
        with path.open(encoding="utf-8-sig", newline="") as fh:
            rows = list(csv.DictReader(fh))
        if len(rows) != 1:
            raise ValueError(f"Expected one CSV row, found {len(rows)}")
        data = rows[0]
    else:
        raise ValueError(f"{path.name}: expected a .json or .csv record (for XML input use `dgh pf normalize`)")
    bad = [k for k, v in data.items() if not isinstance(v, (str, type(None)))]
    if bad:
        raise ValueError(f"Nested values not supported for fields: {bad}")
    return {k: "" if v is None else v for k, v in data.items()}


def to_xml(record: dict[str, str], root: str, fields: list[str] | None, namespace: str | None) -> bytes:
    if fields is not None and set(record) != set(fields):
        raise ValueError(f"Field mismatch: expected {sorted(fields)}, got {sorted(record)}")
    q = (lambda n: f"{{{namespace}}}{n}") if namespace else (lambda n: n)
    el = etree.Element(q(root), nsmap={None: namespace} if namespace else None)
    for key in fields or list(record):
        etree.SubElement(el, q(key)).text = record[key]
    return etree.tostring(el, xml_declaration=True, encoding="UTF-8", pretty_print=True)
