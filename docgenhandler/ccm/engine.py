"""Assembly and rendering. Deterministic: no clock, no randomness, no locale.

assemble(package, record, choices, edits) -> draft XML
render_text(draft) / render_html(draft) -> str
"""
from __future__ import annotations

import datetime as dt
import html
from decimal import Decimal, InvalidOperation

from lxml import etree

from .model import Q, Package, Section

INLINE = {"b", "i", "br"}
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December")


class AssembleError(ValueError):
    """A record or a user action breaks the package's rules."""


def _string(result) -> str:
    if isinstance(result, bool):
        return "true" if result else "false"
    if isinstance(result, float):
        return str(int(result)) if result.is_integer() else repr(result)
    if isinstance(result, list):
        return "".join(r if isinstance(r, str) else "".join(r.itertext()) for r in result)
    return str(result)


def evaluate(record: etree._ElementTree, expr: str) -> str:
    try:
        return _string(record.xpath(expr))
    except etree.XPathError as err:
        raise AssembleError(f"cannot evaluate {expr!r}: {err}") from err


def holds(tree: etree._ElementTree, expr: str | None) -> bool:
    if not expr:
        return True
    try:
        return bool(tree.xpath(f"boolean({expr})"))
    except etree.XPathError as err:
        raise AssembleError(f"cannot evaluate rule {expr!r}: {err}") from err


def fmt(value: str, how: str) -> str:
    if how == "money":
        try:
            return f"${Decimal(value.replace(',', '')).quantize(Decimal('0.01')):,}"
        except InvalidOperation as err:
            raise AssembleError(f"not an amount: {value!r}") from err
    if how == "date":
        try:
            d = dt.date.fromisoformat(value.strip())
        except ValueError as err:
            raise AssembleError(f"not an ISO date: {value!r}") from err
        return f"{MONTHS[d.month - 1]} {d.day}, {d.year}"
    if how == "upper":
        return value.upper()
    return value


def _copy_block(pkg: Package, bid: str, record, into: etree._Element) -> None:
    for para in pkg.blocks[bid]:
        if not isinstance(para.tag, str):
            continue
        out = etree.SubElement(into, "p")
        out.set("block", f"{bid}@{pkg.block_versions[bid]}")
        _inline(para, record, out)


def _inline(src: etree._Element, record, out: etree._Element) -> None:
    out.text = src.text
    for child in src:
        if not isinstance(child.tag, str):
            continue
        local = etree.QName(child).localname
        if local == "field":
            value = fmt(evaluate(record, child.get("select", "")), child.get("format", ""))
            _append_text(out, value)
        elif local in INLINE:
            el = etree.SubElement(out, local)
            _inline(child, record, el)
        else:
            raise AssembleError(f"unsupported element <{local}> in a block (line {child.sourceline})")
        _append_text(out, child.tail)


def _append_text(el: etree._Element, text: str | None) -> None:
    if not text:
        return
    if len(el):
        el[-1].tail = (el[-1].tail or "") + text
    else:
        el.text = (el.text or "") + text


def eligible(sec: Section, record) -> list[str]:
    return [o.block for o in sec.options if holds(record, o.when)]


def clean_text(text: str, limit: int) -> str:
    text = "".join(ch for ch in text if ch in "\n\t" or ord(ch) >= 32).replace("\r\n", "\n").strip()
    if len(text) > limit:
        raise AssembleError(f"text is {len(text)} characters; the limit is {limit}")
    return text


def assemble(pkg: Package, record: etree._ElementTree, choices: dict[str, list[str]] | None = None,
             edits: dict[str, str] | None = None) -> etree._Element:
    """choices=None means batch mode: every eligible option, in package order, up to max."""
    edits = edits or {}
    doc = etree.Element("document", template=pkg.ref)
    for sec in pkg.sections:
        if not holds(record, sec.when):
            continue
        el = etree.SubElement(doc, "section", id=sec.id, type=sec.type)
        if sec.type == "locked":
            _copy_block(pkg, sec.block, record, el)
        elif sec.type == "field":
            etree.SubElement(el, "p").text = fmt(evaluate(record, sec.select), sec.format)
        elif sec.type == "choice":
            allowed = eligible(sec, record)
            picked = allowed[:sec.max] if choices is None or sec.id not in choices else choices[sec.id]
            bad = [b for b in picked if b not in allowed]
            if bad:
                raise AssembleError(f"section '{sec.id}': option(s) {bad} not allowed for this record; allowed {allowed}")
            if len(set(picked)) != len(picked) or not sec.min <= len(picked) <= sec.max:
                raise AssembleError(f"section '{sec.id}': choose {sec.min} to {sec.max} distinct options, got {picked}")
            for bid in picked:
                _copy_block(pkg, bid, record, el)
        elif sec.type == "editable":
            text = clean_text(edits.get(sec.id, ""), sec.max_chars)
            for para in [p for p in text.split("\n\n") if p.strip()]:
                etree.SubElement(el, "p").text = para.strip()
    unknown = set(edits) - {s.id for s in pkg.sections if s.type == "editable"}
    if unknown:
        raise AssembleError(f"only editable sections take text; refused: {sorted(unknown)}")
    return doc


def routes(pkg: Package, draft: etree._Element) -> list[str]:
    tree = etree.ElementTree(draft)
    return [r.to for r in pkg.routes if holds(tree, r.when)]


def _para_text(p: etree._Element) -> str:
    return "".join(p.itertext()).strip()


def render_text(draft: etree._Element) -> str:
    blocks = []
    for sec in draft:
        paras = [_para_text(p) for p in sec if _para_text(p)]
        if paras:
            blocks.append("\n\n".join(paras))
    return "\n\n".join(blocks) + "\n"


def _html_inline(el: etree._Element) -> str:
    out = html.escape(el.text or "")
    for child in el:
        tag = child.tag if child.tag in INLINE else "span"
        out += "<br>" if tag == "br" else f"<{tag}>{_html_inline(child)}</{tag}>"
        out += html.escape(child.tail or "")
    return out


def render_html(draft: etree._Element) -> str:
    body = []
    for sec in draft:
        paras = "".join(f"<p>{_html_inline(p)}</p>" for p in sec)
        body.append(f'<section data-id="{html.escape(sec.get("id"))}" data-type="{sec.get("type")}">{paras}</section>')
    title = html.escape(draft.get("template", ""))
    return ("<!doctype html><html lang=\"en\"><meta charset=\"utf-8\"><title>" + title + "</title>"
            "<style>body{font:15px/1.5 Georgia,serif;max-width:42rem;margin:2rem auto;color:#111}"
            "section[data-type=editable]{border-left:3px solid #c80;padding-left:.6rem}</style><body>"
            + "".join(body) + "</body></html>\n")


def draft_bytes(draft: etree._Element) -> bytes:
    return etree.tostring(draft, xml_declaration=True, encoding="UTF-8", pretty_print=True)
