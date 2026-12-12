"""Analogous composition engine: XSLT 1.0 templates applied to XML records in batch.

Pairs TEMPLATE_DIR/<stem>.xsl with DATA_DIR/<stem>.xml (or every record in DATA_DIR with
one stylesheet), writes OUT/<stem>.xml and OUT/_compose_report.json, and classifies each
item as OK, COMPILE_ERROR, DATA_ERROR or RUNTIME_ERROR so one broken template never stops
the batch, the way a real batch run behaves. `parity` compares two runs canonically
(PASS / DIFF / ERROR / MISSING) with the same outcome vocabulary as docgen-profiler.

This rehearses the template and data layers. It is not xPression's engine; use it to
reproduce and narrow a defect before taking the fix to Designer.
"""
from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path

from lxml import etree

from .preflight import secure_parser, semantic_diff


def compose_one(xsl: Path, record: Path, out: Path, params: dict | None = None) -> dict:
    res = {"id": record.stem, "template": xsl.name, "record": record.name, "status": None, "error": None}
    t0 = time.perf_counter()
    try:
        transform = etree.XSLT(etree.parse(str(xsl), secure_parser()))
    except etree.XMLSyntaxError as e:
        res.update(status="COMPILE_ERROR", error=f"template parse error: {e}")
        return res
    except etree.XSLTParseError as e:
        res.update(status="COMPILE_ERROR", error=f"xslt compile error: {e}")
        return res
    try:
        doc = etree.parse(str(record), secure_parser())
        result = transform(doc, **{k: etree.XSLT.strparam(v) for k, v in (params or {}).items()})
        if transform.error_log:
            res["messages"] = [str(m) for m in transform.error_log]
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(bytes(result) if result.getroot() is None else
                        etree.tostring(result, pretty_print=True, xml_declaration=True, encoding="UTF-8"))
        res["status"] = "OK"
    except etree.XMLSyntaxError as e:
        res.update(status="DATA_ERROR", error=f"record parse error: {e}")
    except etree.XSLTApplyError as e:
        res.update(status="RUNTIME_ERROR", error=f"transform error: {e}")
    res["ms"] = round((time.perf_counter() - t0) * 1000, 1)
    return res


def compose_batch(templates: Path, data: Path, out: Path, params: dict | None = None) -> dict:
    """templates may be a folder of <stem>.xsl or a single .xsl applied to every record."""
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(f"{out} is not empty; every compose run writes to a new folder")
    out.mkdir(parents=True, exist_ok=True)
    records = sorted(data.glob("*.xml")) if data.is_dir() else [data]
    items = []
    for rec in records:
        xsl = templates if templates.is_file() else templates / f"{rec.stem}.xsl"
        if not xsl.exists():
            items.append({"id": rec.stem, "status": "NO_TEMPLATE", "error": f"{xsl.name} not found"})
            continue
        items.append(compose_one(xsl, rec, out / f"{rec.stem}.xml", params))
    counts: dict[str, int] = {}
    for it in items:
        counts[it["status"]] = counts.get(it["status"], 0) + 1
    rep = {"schema": "docgenhandler.compose/1", "started": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
           "templates": str(templates), "data": str(data), "counts": counts, "items": items}
    (out / "_compose_report.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    return rep


def _canon(path: Path) -> bytes | None:
    try:
        return etree.tostring(etree.parse(str(path), secure_parser(remove_blank_text=True)), method="c14n")
    except (etree.XMLSyntaxError, OSError):
        return None


def parity(baseline: Path, candidate: Path, explain: bool = True) -> dict:
    rows = []
    for b in sorted(baseline.glob("*.xml")):
        c = candidate / b.name
        if not c.exists():
            status, diffs = "MISSING", []
        else:
            cb, cc = _canon(b), _canon(c)
            if cc is None:
                status, diffs = "ERROR", []
            elif cb == cc:
                status, diffs = "PASS", []
            else:
                status = "DIFF"
                diffs = semantic_diff(etree.parse(str(b), secure_parser(remove_blank_text=True)).getroot(),
                                      etree.parse(str(c), secure_parser(remove_blank_text=True)).getroot(),
                                      {}) if explain else []
        rows.append({"id": b.stem, "status": status, "diffs": diffs[:20]})
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    return {"schema": "docgenhandler.parity/1", "baseline": str(baseline), "candidate": str(candidate),
            "counts": counts, "items": rows}
