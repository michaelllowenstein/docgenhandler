
"""Write templates as plain text, compile them to a package.

The authoring format is meant for people who think in documents, not XML:

    ---
    id: CLAIM_ACK
    version: 3
    ---
    # locked header
    Example Life Insurance Company
    # field greeting
    concat('Dear ', /record/holder/name, ',')
    # choice body min=1 max=2
    ## option ack-standard
    We received claim {{/record/claim/id}} on {{/record/claim/date|date}}.
    ## option ack-ny when="/record/policy/state = 'NY'"
    New York residents: see the enclosed notice.
    # editable note max-chars=1200
    # locked ny-notice when="/record/policy/state = 'NY'"
    Required New York notice text.
    # route compliance when="/document/section[@id='note'][normalize-space()]"

Lines under a heading are paragraphs (a blank line starts a new one).
{{xpath}} or {{xpath|money|date|upper}} inserts a field; **text** is bold.
"""
from __future__ import annotations

import re
import shlex
from pathlib import Path

from lxml import etree

from .model import NS, SECTION_TYPES

FIELD = re.compile(r"\{\{(.+?)\}\}")
BOLD = re.compile(r"\*\*(.+?)\*\*")


class AuthorError(ValueError):
    pass


def _attrs(tokens: list[str], line_no: int) -> dict[str, str]:
    out = {}
    for t in tokens:
        if "=" not in t:
            raise AuthorError(f"line {line_no}: expected key=value, got {t!r}")
        k, v = t.split("=", 1)
        out[k] = v
    return out


def _paragraphs(lines: list[str]) -> list[str]:
    text = "\n".join(lines).strip()
    return [" ".join(p.split()) for p in re.split(r"\n\s*\n", text) if p.strip()] if text else []


def _para_xml(parent: etree._Element, text: str) -> None:
    p = etree.SubElement(parent, f"{{{NS}}}p")
    last = None
    pos = 0
    tokens = sorted([(m.start(), m.end(), "field", m.group(1)) for m in FIELD.finditer(text)]
                    + [(m.start(), m.end(), "b", m.group(1)) for m in BOLD.finditer(text)])
    for start, end, kind, inner in tokens:
        if start < pos:
            raise AuthorError(f"overlapping markup in {text!r}")
        chunk = text[pos:start]
        if last is None:
            p.text = (p.text or "") + chunk
        else:
            last.tail = (last.tail or "") + chunk
        if kind == "field":
            select, _, how = inner.partition("|")
            last = etree.SubElement(p, f"{{{NS}}}field", select=select.strip())
            if how.strip():
                last.set("format", how.strip())
        else:
            last = etree.SubElement(p, f"{{{NS}}}b")
            last.text = inner
        pos = end
    rest = text[pos:]
    if last is None:
        p.text = (p.text or "") + rest
    else:
        last.tail = (last.tail or "") + rest


def compile_text(source: str) -> bytes:
    lines = source.splitlines()
    if not lines or lines[0].strip() != "---":
        raise AuthorError("line 1: expected '---' front matter with id and version")
    meta, i = {}, 1
    while i < len(lines) and lines[i].strip() != "---":
        k, _, v = lines[i].partition(":")
        meta[k.strip()] = v.strip()
        i += 1
    if i == len(lines) or "id" not in meta or "version" not in meta:
        raise AuthorError("front matter needs id and version, closed by '---'")
    root = etree.Element(f"{{{NS}}}template", nsmap={None: NS}, id=meta["id"], version=meta["version"])
    blocks: list[etree._Element] = []
    items: list[etree._Element] = []
    current: dict | None = None

    def flush() -> None:
        if current is None:
            return
        kind, el, body, line_no = current["kind"], current["el"], current["body"], current["line"]
        paras = _paragraphs(body)
        if kind in ("locked", "option"):
            if not paras:
                raise AuthorError(f"line {line_no}: '{current['id']}' has no text")
            block = etree.Element(f"{{{NS}}}block", id=current["id"], version=current.get("bver", "1"))
            for para in paras:
                _para_xml(block, para)
            blocks.append(block)
            el.set("block", current["id"])
        elif kind == "field":
            if len(paras) != 1:
                raise AuthorError(f"line {line_no}: field '{current['id']}' needs exactly one XPath line")
            el.set("select", paras[0])
        elif paras:
            raise AuthorError(f"line {line_no}: '{current['id']}' ({kind}) takes no body text")

    choice = None
    for n, raw in enumerate(lines[i + 1:], start=i + 2):
        if raw.startswith("## "):
            flush()
            parts = shlex.split(raw[3:])
            if not parts or parts[0] != "option" or len(parts) < 2 or choice is None:
                raise AuthorError(f"line {n}: '## option ID [when=...]' must follow a '# choice' heading")
            a = _attrs(parts[2:], n)
            opt = etree.SubElement(choice, f"{{{NS}}}option")
            if "when" in a:
                opt.set("when", a.pop("when"))
            current = {"kind": "option", "id": parts[1], "el": opt, "body": [], "line": n, "bver": a.pop("version", "1")}
        elif raw.startswith("# "):
            flush()
            parts = shlex.split(raw[2:])
            if len(parts) < 2:
                raise AuthorError(f"line {n}: expected '# TYPE ID [key=value ...]'")
            kind, sid, a = parts[0], parts[1], _attrs(parts[2:], n)
            if kind == "route":
                if "when" not in a:
                    raise AuthorError(f"line {n}: route needs when=")
                items.append(etree.Element(f"{{{NS}}}route", to=sid, when=a["when"]))
                current, choice = None, None
                continue
            if kind not in SECTION_TYPES:
                raise AuthorError(f"line {n}: type must be one of {SECTION_TYPES} or route")
            bver = a.pop("version", "1")
            sec = etree.Element(f"{{{NS}}}section", id=sid, type=kind, **a)
            items.append(sec)
            choice = sec if kind == "choice" else None
            current = {"kind": kind, "id": sid, "el": sec, "body": [], "line": n, "bver": bver}
        else:
            if current is None:
                if raw.strip():
                    raise AuthorError(f"line {n}: text outside a section")
                continue
            current["body"].append(raw)
    flush()
    for b in blocks:
        root.append(b)
    for it in items:
        root.append(it)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def compile_file(src: Path, out: Path) -> None:
    if out.exists():
        raise FileExistsError(f"{out} exists")
    out.write_bytes(compile_text(src.read_text(encoding="utf-8-sig")))
