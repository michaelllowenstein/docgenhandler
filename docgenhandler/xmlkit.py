"""XML helpers: safe parsing, XSD validation, namespace-aware diff, XSL lint.

Everything here treats input files as untrusted client data: no network,
no DTD loading, no entity expansion.
"""
from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from lxml import etree

XSL_NS = "http://www.w3.org/1999/XSL/Transform"
MASK = "⁣MASKED⁣"


def safe_parser(strip_blank: bool = False) -> etree.XMLParser:
    return etree.XMLParser(
        resolve_entities=False,
        no_network=True,
        load_dtd=False,
        dtd_validation=False,
        huge_tree=False,
        remove_blank_text=strip_blank,
        remove_comments=False,
    )


def parse(path: Path | str, strip_blank: bool = False) -> etree._ElementTree:
    return etree.parse(str(path), safe_parser(strip_blank))


# --------------------------------------------------------------------------- validation

@dataclass
class Problem:
    file: str
    line: int | None
    message: str
    kind: str = "error"

    def as_dict(self) -> dict:
        return {"file": self.file, "line": self.line, "kind": self.kind, "message": self.message}


def validate(xml_path: Path, xsd_path: Path | None = None) -> list[Problem]:
    """Well-formedness, and XSD validity when a schema is given."""
    try:
        doc = parse(xml_path)
    except etree.XMLSyntaxError as err:
        return [Problem(str(xml_path), err.lineno, f"not well-formed: {err.msg}", "malformed")]
    if xsd_path is None:
        return []
    schema = etree.XMLSchema(parse(xsd_path))
    if schema.validate(doc):
        return []
    return [Problem(str(xml_path), e.line, e.message, "schema") for e in schema.error_log]


# --------------------------------------------------------------------------- normalized diff

@dataclass
class XmlOptions:
    ignore_whitespace: bool = True     # drop whitespace-only text, trim text
    ignore_comments: bool = True
    ignore_pi: bool = True
    masks: list[str] = field(default_factory=list)          # XPath 1.0 expressions
    namespaces: dict[str, str] = field(default_factory=dict)  # prefixes used by masks


@dataclass
class XmlDiff:
    path: str
    change: str          # text | attribute | added | removed | renamed | namespace
    baseline: str | None
    candidate: str | None
    hint: str | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in self.__dict__.items() if v is not None}


def _apply_masks(tree: etree._ElementTree, opts: XmlOptions) -> int:
    hits = 0
    for expr in opts.masks:
        for node in tree.xpath(expr, namespaces=opts.namespaces or None):
            hits += 1
            if isinstance(node, etree._Element):
                for child in list(node):
                    node.remove(child)
                node.text = MASK
            elif getattr(node, "is_attribute", False):
                node.getparent().set(node.attrname, MASK)
            elif getattr(node, "is_text", False) or getattr(node, "is_tail", False):
                parent = node.getparent()
                if node.is_text:
                    parent.text = MASK
                else:
                    parent.tail = MASK
    return hits


def _clean(tree: etree._ElementTree, opts: XmlOptions) -> etree._Element:
    root = tree.getroot()
    for node in list(root.iter()):
        if (opts.ignore_comments and isinstance(node, etree._Comment)) or (
            opts.ignore_pi and isinstance(node, etree._ProcessingInstruction)
        ):
            parent = node.getparent()
            if parent is not None:
                # keep the tail text that followed the removed node
                prev = node.getprevious()
                if node.tail:
                    if prev is not None:
                        prev.tail = (prev.tail or "") + node.tail
                    else:
                        parent.text = (parent.text or "") + node.tail
                parent.remove(node)
    if opts.ignore_whitespace:
        for el in root.iter(etree.Element):
            if el.text is not None:
                el.text = el.text.strip() or None
            if el.tail is not None:
                el.tail = el.tail.strip() or None
    return root


def _name(el: etree._Element) -> str:
    """Clark notation {uri}local: prefix-agnostic, namespace-aware."""
    return el.tag if isinstance(el.tag, str) else str(el.tag)


def _local(clark: str) -> str:
    return clark.rsplit("}", 1)[-1]


def _ns(clark: str) -> str:
    return clark[1:].split("}", 1)[0] if clark.startswith("{") else ""


def _number(text: str | None) -> Decimal | None:
    if text is None:
        return None
    t = text.strip().replace(",", "").lstrip("$")
    try:
        return Decimal(t)
    except InvalidOperation:
        return None


_MOJIBAKE = re.compile("[ÃÂ][\u0080-¿]|�")


def _hint(base: str | None, cand: str | None) -> str | None:
    """Suggested root cause, matching the defect-register taxonomy. Only a hint."""
    if (base or "") and not (cand or ""):
        return "field_mapping"
    if not (base or "") and (cand or ""):
        return "field_mapping"
    nb, nc = _number(base), _number(cand)
    if nb is not None and nc is not None:
        return "rounding_precision"
    if _MOJIBAKE.search(cand or "") or _MOJIBAKE.search(base or ""):
        return "encoding_locale"
    return None


def _path(parent: str, el: etree._Element, index: int) -> str:
    return f"{parent}/{_local(_name(el))}[{index}]"


def _children(el: etree._Element) -> list[etree._Element]:
    return [c for c in el if isinstance(c.tag, str)]


def _walk(b: etree._Element, c: etree._Element, path: str, out: list[XmlDiff], limit: int) -> None:
    if len(out) >= limit:
        return
    if _name(b) != _name(c):
        if _local(_name(b)) == _local(_name(c)):
            out.append(XmlDiff(path, "namespace", _ns(_name(b)), _ns(_name(c)), "namespace_drift"))
        else:
            out.append(XmlDiff(path, "renamed", _local(_name(b)), _local(_name(c))))
        return
    # attributes, compared by expanded name
    ab, ac = dict(b.attrib), dict(c.attrib)
    for key in sorted(ab.keys() | ac.keys()):
        if ab.get(key) != ac.get(key):
            out.append(XmlDiff(f"{path}/@{_local(key)}", "attribute", ab.get(key), ac.get(key),
                               _hint(ab.get(key), ac.get(key))))
    if (b.text or None) != (c.text or None):
        out.append(XmlDiff(f"{path}/text()", "text", b.text, c.text, _hint(b.text, c.text)))
    kb, kc = _children(b), _children(c)
    matcher = difflib.SequenceMatcher(a=[_name(x) for x in kb], b=[_name(x) for x in kc], autojunk=False)
    counters: dict[str, int] = {}

    def idx(el: etree._Element) -> int:
        counters[_name(el)] = counters.get(_name(el), 0) + 1
        return counters[_name(el)]

    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            for x, y in zip(kb[i1:i2], kc[j1:j2]):
                child = _path(path, x, idx(x))
                _walk(x, y, child, out, limit)
                if (x.tail or None) != (y.tail or None):
                    out.append(XmlDiff(f"{child}/tail()", "text", x.tail, y.tail, _hint(x.tail, y.tail)))
            continue
        removed, added = kb[i1:i2], kc[j1:j2]
        # same local name, different namespace: classic namespace drift
        if op == "replace" and len(removed) == len(added) and all(
            _local(_name(x)) == _local(_name(y)) for x, y in zip(removed, added)
        ):
            for x, y in zip(removed, added):
                out.append(XmlDiff(_path(path, x, idx(x)), "namespace", _ns(_name(x)), _ns(_name(y)),
                                   "namespace_drift"))
            continue
        for x in removed:
            out.append(XmlDiff(_path(path, x, idx(x)), "removed", etree.tostring(x, encoding="unicode")[:200],
                               None, "conditional_logic"))
        for y in added:
            out.append(XmlDiff(f"{path}/{_local(_name(y))}[+]", "added", None,
                               etree.tostring(y, encoding="unicode")[:200], "conditional_logic"))


def load_normalized(path: Path, opts: XmlOptions) -> tuple[etree._Element, int]:
    tree = parse(path)
    hits = _apply_masks(tree, opts)
    return _clean(tree, opts), hits


def fingerprint(root: etree._Element) -> str:
    """Prefix-independent hash of a normalized tree."""
    h = hashlib.sha256()

    def emit(el: etree._Element) -> None:
        h.update(b"<" + _name(el).encode())
        for k in sorted(el.attrib):
            h.update(b"\x00@" + k.encode() + b"=" + el.attrib[k].encode())
        h.update(b"\x00t" + (el.text or "").encode())
        for c in _children(el):
            emit(c)
            h.update(b"\x00T" + (c.tail or "").encode())
        h.update(b">")

    emit(root)
    return h.hexdigest()


def diff_files(baseline: Path, candidate: Path, opts: XmlOptions | None = None, limit: int = 200) -> dict:
    opts = opts or XmlOptions()
    rb, mb = load_normalized(baseline, opts)
    rc, mc = load_normalized(candidate, opts)
    diffs: list[XmlDiff] = []
    _walk(rb, rc, f"/{_local(_name(rb))}[1]", diffs, limit)
    hints = sorted({d.hint for d in diffs if d.hint})
    return {
        "equal": not diffs,
        "baseline_fingerprint": fingerprint(rb),
        "candidate_fingerprint": fingerprint(rc),
        "masked_nodes": {"baseline": mb, "candidate": mc},
        "differences": [d.as_dict() for d in diffs],
        "truncated": len(diffs) >= limit,
        "suggested_root_causes": hints,
    }


# --------------------------------------------------------------------------- XSL lint

XPATH_ATTRS = {"select", "test", "match", "use", "count", "from", "value", "group-by",
               "group-adjacent", "group-starting-with", "group-ending-with"}
_PREFIX = re.compile(r"(?<![\w.:$-])([A-Za-z_][\w.-]*):(?![:])(?=[A-Za-z_*])")
_STRING = re.compile(r"\"[^\"]*\"|'[^']*'")
_AVT = re.compile(r"\{([^{}]*)\}")


def _prefixes(expr: str) -> set[str]:
    return set(_PREFIX.findall(_STRING.sub("''", expr)))


def lint_xsl(path: Path) -> dict:
    """Compile every XPath in an XSL file and check namespace prefixes.

    Catches the 'malformed XPath' and 'namespace drift' defect classes before
    the composition engine does. XSLT 2.0/3.0 syntax is outside libxml2's
    XPath 1.0 grammar, so those stylesheets are reported for a Saxon check.
    """
    problems: list[Problem] = []
    try:
        tree = parse(path)
    except etree.XMLSyntaxError as err:
        return {"file": str(path), "version": None, "expressions": 0,
                "problems": [Problem(str(path), err.lineno, f"not well-formed: {err.msg}", "malformed").as_dict()]}
    root = tree.getroot()
    version = root.get("version")
    xpath1 = version in (None, "1.0")
    if root.tag not in (f"{{{XSL_NS}}}stylesheet", f"{{{XSL_NS}}}transform"):
        problems.append(Problem(str(path), root.sourceline, "root is not xsl:stylesheet/xsl:transform", "structure"))
    checked = 0
    for el in root.iter(etree.Element):
        in_xsl = isinstance(el.tag, str) and el.tag.startswith(f"{{{XSL_NS}}}")
        nsmap = {k: v for k, v in el.nsmap.items() if k}
        for attr, value in el.attrib.items():
            local = _local(attr)
            if in_xsl and local in XPATH_ATTRS:
                exprs = [value]
            elif not in_xsl and "{" in value:
                exprs = _AVT.findall(value.replace("{{", "").replace("}}", ""))
            else:
                continue
            for expr in exprs:
                checked += 1
                missing = sorted(p for p in _prefixes(expr) if p not in nsmap and p not in ("xml",))
                if missing:
                    problems.append(Problem(str(path), el.sourceline,
                                            f"{local}=\"{expr}\": undeclared prefix {', '.join(missing)}",
                                            "namespace"))
                if xpath1:
                    try:
                        etree.XPath(expr, namespaces=nsmap or None)
                    except etree.XPathSyntaxError as err:
                        problems.append(Problem(str(path), el.sourceline,
                                                f"{local}=\"{expr}\": {err}", "xpath"))
    if xpath1 and not any(p.kind in ("xpath", "malformed") for p in problems):
        try:
            etree.XSLT(tree)
        except etree.XSLTParseError as err:
            for entry in err.error_log:
                problems.append(Problem(str(path), entry.line, entry.message, "xslt"))
    elif not xpath1:
        problems.append(Problem(str(path), root.sourceline,
                                f"XSLT {version}: XPath 2.0+ not checked here; compile with Saxon-HE", "warning"))
    return {"file": str(path), "version": version, "expressions": checked,
            "problems": [p.as_dict() for p in problems]}


def transform(xsl: Path, xml: Path, out: Path, params: dict[str, str] | None = None) -> list[str]:
    """Run an XSLT 1.0 stylesheet with lxml. Returns the transform's messages."""
    style = etree.XSLT(parse(xsl), access_control=etree.XSLTAccessControl(
        read_file=True, write_file=False, create_dir=False, read_network=False, write_network=False))
    result = style(parse(xml), **{k: etree.XSLT.strparam(v) for k, v in (params or {}).items()})
    out.write_bytes(bytes(result))
    return [str(e) for e in style.error_log]
