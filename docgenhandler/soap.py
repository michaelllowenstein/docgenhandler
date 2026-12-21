"""1.1.9: `dgh soap`, web-service contract drift between xPression releases.

Callers built against the 4.6 web services (Pilotfish direct calls, FAST interfaces, the
application-split process) can fail against 23.4 when the WSDL changed: a new target namespace, a
renamed operation or element, a new required element, another child order, SOAP 1.1 vs 1.2, or a
moved endpoint. This module finds those failures and repairs request files, driven only by the
WSDLs you supply. It knows no OpenText element names of its own.

  contract  WSDL (+ local XSD imports) -> contract.json (operations, request shapes, endpoints)
  diff      old contract vs new contract -> impact report + DRAFT map.json for review
  check     request files (XML, raw HTTP dumps, MTOM) against a contract -> findings per file
  logscan   SOAP / JAX-WS / CXF / JAXB faults in logs, clustered; derives map hints from
            "expected X, found Y" messages; can extract logged request envelopes to files
  fix       apply a reviewed map.json to request files -> new files + masked diffs + manifest;
            originals are never touched; re-checked against the contract when one is given
  callers   find code and config that call the services (endpoints, namespaces, operations)

Values are never printed. Reports name elements, files and line numbers only; diffs mask text
content unless --raw-diff is given. Everything is read-only except files written under --out.
"""
from __future__ import annotations

import csv
import difflib
import hashlib
import json
import re
import sys
from collections import Counter, defaultdict
from copy import deepcopy
from pathlib import Path

from lxml import etree

XS = "http://www.w3.org/2001/XMLSchema"
WSDL = "http://schemas.xmlsoap.org/wsdl/"
WSOAP11 = "http://schemas.xmlsoap.org/wsdl/soap/"
WSOAP12 = "http://schemas.xmlsoap.org/wsdl/soap12/"
ENV11 = "http://schemas.xmlsoap.org/soap/envelope/"
ENV12 = "http://www.w3.org/2003/05/soap-envelope"
ENV = {ENV11: "1.1", ENV12: "1.2"}
XSI = "http://www.w3.org/2001/XMLSchema-instance"
BUILTIN = "xs:"
SEVERITY = {"PARSE": "error", "NOT_SOAP": "error", "SOAP_VERSION": "error", "UNKNOWN_OPERATION": "error",
            "NAMESPACE": "error", "UNEXPECTED_ELEMENT": "error", "MISSING_REQUIRED": "error",
            "ORDER": "warn", "SOAPACTION": "warn", "EMPTY_BODY": "error", "TOO_MANY": "warn"}


# --------------------------------------------------------------------------- helpers

def qn(ns: str, local: str) -> str:
    return f"{{{ns}}}{local}" if ns else local


def split(q: str) -> tuple[str, str]:
    if q.startswith("{"):
        ns, _, local = q[1:].partition("}")
        return ns, local
    return "", q


def local(tag) -> str:
    return etree.QName(tag).localname if isinstance(tag, str) else ""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _files(paths, exts=None):
    for p in map(Path, paths):
        if p.is_dir():
            for f in sorted(p.rglob("*")):
                if f.is_file() and (exts is None or f.suffix.lower() in exts):
                    yield f
        elif p.is_file():
            yield p
        else:
            raise OSError(f"not found: {p}")


def _near(name: str, options) -> str:
    m = difflib.get_close_matches(name, list(options), n=1, cutoff=0.6)
    if not m:
        low = {o.lower(): o for o in options}
        return low.get(name.lower(), "")
    return m[0]


# --------------------------------------------------------------------------- contract

class _Schemas:
    """Global elements and named complex types from every xs:schema reachable from the WSDL."""

    def __init__(self):
        self.elements: dict[str, etree._Element] = {}
        self.types: dict[str, etree._Element] = {}
        self.qualified: dict[str, bool] = {}  # schema targetNamespace -> elementFormDefault=qualified
        self.seen: set[str] = set()
        self.missing: list[str] = []

    def add(self, schema: etree._Element, base: Path):
        tns = schema.get("targetNamespace", "")
        self.qualified[tns] = schema.get("elementFormDefault") == "qualified"
        for child in schema:
            tag = child.tag if isinstance(child.tag, str) else ""
            if tag in (f"{{{XS}}}import", f"{{{XS}}}include") and child.get("schemaLocation"):
                p = _locate(base, child.get("schemaLocation"))
                key = str(p.resolve()) if p.exists() else str(p)
                if key in self.seen:
                    continue
                self.seen.add(key)
                if not p.exists():
                    self.missing.append(child.get("schemaLocation"))
                    continue
                sub = etree.parse(str(p)).getroot()
                if sub.tag == f"{{{XS}}}schema":
                    if tag.endswith("include") and not sub.get("targetNamespace"):
                        sub.set("targetNamespace", tns)
                    self.add(sub, p.parent)
            elif tag == f"{{{XS}}}element" and child.get("name"):
                self.elements[qn(tns, child.get("name"))] = child
            elif tag == f"{{{XS}}}complexType" and child.get("name"):
                self.types[qn(tns, child.get("name"))] = child


def _locate(base: Path, loc: str) -> Path:
    """A schema location as a local file. URLs (e.g. ...?xsd=types.xsd or ...?xsd=1) are looked up beside
    the WSDL: by the query value, the last path segment, or the whole tail with ?=& replaced by _."""
    if not re.match(r"^[a-z]+://", loc, re.I):
        return base / loc
    tail = loc.rsplit("/", 1)[-1]
    cands = []
    if "=" in tail:
        cands.append(tail.rsplit("=", 1)[-1])
    cands += [tail.split("?")[0], re.sub(r"[?=&]", "_", tail)]
    for c in cands:
        if c and (base / c).exists():
            return base / c
    return base / re.sub(r"[?=&]", "_", tail)


def _resolve(el: etree._Element, value: str) -> str:
    prefix, _, name = value.rpartition(":")
    ns = el.nsmap.get(prefix or None, "")
    if ns == XS:
        return BUILTIN + name
    return qn(ns, name)


def _tns(el: etree._Element) -> str:
    for a in el.iterancestors(f"{{{XS}}}schema"):
        return a.get("targetNamespace", "")
    return ""


class _Builder:
    def __init__(self, s: _Schemas):
        self.s = s
        self.types: dict[str, dict] = {}

    def type_key(self, ct: etree._Element, hint: str) -> str:
        key = qn(_tns(ct), ct.get("name")) if ct.get("name") else f"#anon:{hint}"
        if key in self.types:
            return key
        self.types[key] = {"compositor": "sequence", "children": [], "any": False}  # placeholder (recursion)
        self.types[key] = self._shape(ct, hint)
        return key

    def _shape(self, ct: etree._Element, hint: str) -> dict:
        shape = {"compositor": "sequence", "children": [], "any": False}
        ext = ct.find(f"{{{XS}}}complexContent/{{{XS}}}extension")
        body = ct
        if ext is not None:
            base = _resolve(ext, ext.get("base", ""))
            if base in self.s.types:
                bk = self.type_key(self.s.types[base], base)
                shape["children"].extend(deepcopy(self.types[bk]["children"]))
                shape["any"] = self.types[bk]["any"]
            body = ext
        self._particles(body, shape, hint, optional=False)
        return shape

    def _particles(self, node, shape, hint, optional):
        for c in node:
            t = c.tag if isinstance(c.tag, str) else ""
            if t in (f"{{{XS}}}sequence", f"{{{XS}}}all", f"{{{XS}}}choice"):
                if t.endswith("all"):
                    shape["compositor"] = "all"
                opt = optional or t.endswith("choice") or c.get("minOccurs") == "0"
                self._particles(c, shape, hint, opt)
            elif t == f"{{{XS}}}any":
                shape["any"] = True
            elif t == f"{{{XS}}}element":
                shape["children"].append(self.child(c, hint, optional))

    def child(self, c, hint, optional) -> dict:
        tns = _tns(c)
        if c.get("ref"):
            ref = _resolve(c, c.get("ref"))
            ns, name = split(ref)
            decl = self.s.elements.get(ref)
        else:
            name = c.get("name")
            form = c.get("form")
            q = form == "qualified" if form else self.s.qualified.get(tns, False)
            ns = tns if q else ""
            decl = c
        mn = 0 if optional else int(c.get("minOccurs", "1"))
        mx = c.get("maxOccurs", "1")
        typ = ""
        if decl is not None:
            if decl.get("type"):
                t = _resolve(decl, decl.get("type"))
                typ = self.type_key(self.s.types[t], t) if t in self.s.types else t
            else:
                ct = decl.find(f"{{{XS}}}complexType")
                if ct is not None:
                    typ = self.type_key(ct, f"{hint}/{name}")
                else:
                    typ = BUILTIN + "anySimpleType"
        return {"name": name, "ns": ns, "min": mn, "max": mx, "type": typ}

    def element(self, q: str) -> dict:
        decl = self.s.elements.get(q)
        if decl is None:
            return {"name": split(q)[1], "ns": split(q)[0], "type": "", "missing": True}
        ns, name = split(q)
        if decl.get("type"):
            t = _resolve(decl, decl.get("type"))
            typ = self.type_key(self.s.types[t], t) if t in self.s.types else t
        else:
            ct = decl.find(f"{{{XS}}}complexType")
            typ = self.type_key(ct, name) if ct is not None else BUILTIN + "anySimpleType"
        return {"name": name, "ns": ns, "type": typ}


def build_contract(wsdl_path: Path) -> dict:
    root = etree.parse(str(wsdl_path)).getroot()
    if root.tag != f"{{{WSDL}}}definitions":
        raise ValueError(f"{wsdl_path}: not a WSDL 1.1 definitions document (root {root.tag})")
    tns = root.get("targetNamespace", "")
    s = _Schemas()
    for schema in root.iterfind(f"{{{WSDL}}}types/{{{XS}}}schema"):
        s.add(schema, wsdl_path.parent)
    for imp in root.iterfind(f"{{{WSDL}}}import"):
        loc = imp.get("location", "")
        p = _locate(wsdl_path.parent, loc)
        if p.exists():
            sub = etree.parse(str(p)).getroot()
            if sub.tag == f"{{{XS}}}schema":
                s.add(sub, p.parent)
            else:
                for schema in sub.iterfind(f"{{{WSDL}}}types/{{{XS}}}schema"):
                    s.add(schema, p.parent)
        else:
            s.missing.append(loc)
    b = _Builder(s)
    messages = {}
    for m in root.iterfind(f"{{{WSDL}}}message"):
        parts = [_resolve(p, p.get("element")) if p.get("element") else "" for p in m.iterfind(f"{{{WSDL}}}part")]
        messages[qn(tns, m.get("name"))] = [x for x in parts if x]
    ops = {}
    for pt in root.iterfind(f"{{{WSDL}}}portType"):
        for op in pt.iterfind(f"{{{WSDL}}}operation"):
            inp = op.find(f"{{{WSDL}}}input")
            out = op.find(f"{{{WSDL}}}output")
            ins = messages.get(_resolve(inp, inp.get("message")), []) if inp is not None else []
            outs = messages.get(_resolve(out, out.get("message")), []) if out is not None else []
            ops[op.get("name")] = {"portType": pt.get("name"), "input": ins, "output": outs,
                                   "soapAction": "", "soap": ""}
    for bd in root.iterfind(f"{{{WSDL}}}binding"):
        ver = "1.2" if bd.find(f"{{{WSOAP12}}}binding") is not None else (
            "1.1" if bd.find(f"{{{WSOAP11}}}binding") is not None else "")
        for op in bd.iterfind(f"{{{WSDL}}}operation"):
            so = op.find(f"{{{WSOAP11}}}operation")
            if so is None:
                so = op.find(f"{{{WSOAP12}}}operation")
            o = ops.get(op.get("name"))
            if o is not None:
                o["soap"] = o["soap"] or ver
                if so is not None and so.get("soapAction"):
                    o["soapAction"] = so.get("soapAction")
    endpoints = []
    for svc in root.iterfind(f"{{{WSDL}}}service"):
        for port in svc.iterfind(f"{{{WSDL}}}port"):
            for addr in port:
                if isinstance(addr.tag, str) and local(addr.tag) == "address" and addr.get("location"):
                    endpoints.append({"service": svc.get("name"), "port": port.get("name"),
                                      "soap": "1.2" if addr.tag.startswith(f"{{{WSOAP12}}}") else "1.1",
                                      "location": addr.get("location")})
    elements = {}
    for o in ops.values():
        for q in o["input"] + o["output"]:
            elements[q] = b.element(q)
    for q in s.elements:  # every global element, so requests that use another wrapper still resolve
        elements.setdefault(q, b.element(q))
    return {"kind": "dgh-soap-contract", "version": 1, "source": wsdl_path.name, "sha256": sha(wsdl_path.read_bytes()),
            "targetNamespace": tns, "operations": ops, "elements": elements, "types": b.types,
            "endpoints": endpoints, "unresolved_imports": s.missing}


def load_contract(p: str | Path) -> dict:
    p = Path(p)
    if p.suffix.lower() == ".json":
        c = json.loads(p.read_text(encoding="utf-8"))
        if c.get("kind") != "dgh-soap-contract":
            raise ValueError(f"{p}: not a dgh soap contract (make one with: dgh soap contract <wsdl>)")
        return c
    return build_contract(p)


def _ops_by_input(c: dict) -> dict[str, str]:
    out = {}
    for name, o in c["operations"].items():
        for q in o["input"]:
            out[q] = name
    return out


# --------------------------------------------------------------------------- request parsing

_ENV_START = re.compile(rb"<(?:[\w.-]+:)?Envelope\b")
_ENV_END = re.compile(rb"</(?:[\w.-]+:)?Envelope\s*>")


def extract_envelope(raw: bytes) -> tuple[bytes, dict]:
    """The XML envelope out of a raw request file: plain XML, an HTTP dump with headers, or MTOM.
    Returns (xml bytes, info) where info has headers (names lower-cased) and the wrapper kind."""
    info = {"wrapper": "xml", "headers": {}}
    if raw.startswith(b"\xef\xbb\xbf"):
        info["bom"] = True
        raw = raw[3:]
    head = raw[:4096]
    if re.match(rb"^(POST|PUT|HTTP/1\.[01])\b", head):
        info["wrapper"] = "http"
        hdr, _, _ = raw.partition(b"\r\n\r\n") if b"\r\n\r\n" in raw else raw.partition(b"\n\n")
        for line in hdr.decode("latin-1").splitlines()[1:]:
            k, _, v = line.partition(":")
            if v:
                info["headers"][k.strip().lower()] = v.strip()
    if b"Content-Type: application/xop+xml" in raw or re.search(rb"^--(uuid|MIMEBoundary)", raw, re.M):
        info["wrapper"] = "mtom" if info["wrapper"] == "xml" else info["wrapper"] + "+mtom"
    s = _ENV_START.search(raw)
    e = None
    for e in _ENV_END.finditer(raw):
        pass
    if s and e and e.end() > s.start():
        decl = re.search(rb"<\?xml[^>]*\?>", raw[:s.start()])
        body = raw[s.start():e.end()]
        if (s.start() > 0 and raw[:s.start()].strip() and not (decl and raw[:s.start()].strip() == decl.group(0))):
            info["wrapper"] = info["wrapper"] if info["wrapper"] != "xml" else "embedded"
        return ((decl.group(0) + b"\n") if decl else b"") + body, info
    return raw, info


def parse_request(path: Path):
    raw = path.read_bytes()
    xml, info = extract_envelope(raw)
    try:
        root = etree.fromstring(xml, etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=True))
    except etree.XMLSyntaxError as err:
        return None, info, [_f("PARSE", "", f"not well-formed: {err.msg} (line {err.lineno})")]
    return root, info, []


def _f(code, path, msg, **kw) -> dict:
    d = {"code": code, "severity": SEVERITY.get(code, "warn"), "path": path, "message": msg}
    d.update(kw)
    return d


# --------------------------------------------------------------------------- check

def _check_children(el, typ_key, c, path, out, depth=0):
    if depth > 40 or not typ_key or typ_key.startswith(BUILTIN) or typ_key not in c["types"]:
        return
    shape = c["types"][typ_key]
    kids = [k for k in el if isinstance(k.tag, str)]
    decl = shape["children"]
    by_qn = {qn(d["ns"], d["name"]): (i, d) for i, d in enumerate(decl)}
    by_local = defaultdict(list)
    for i, d in enumerate(decl):
        by_local[d["name"]].append((i, d))
    seen = Counter()
    last = -1
    for k in kids:
        kq = etree.QName(k)
        kp = f"{path}/{kq.localname}"
        hit = by_qn.get(qn(kq.namespace or "", kq.localname))
        if hit is None and by_local.get(kq.localname):
            i, d = by_local[kq.localname][0]
            out.append(_f("NAMESPACE", kp, f"element in namespace '{kq.namespace or ''}', contract expects "
                          f"'{d['ns']}'", found_ns=kq.namespace or "", expected_ns=d["ns"]))
            hit = (i, d)
        if hit is None:
            if shape["any"]:
                continue
            sug = _near(kq.localname, [d["name"] for d in decl])
            out.append(_f("UNEXPECTED_ELEMENT", kp, "not in the contract" + (f"; closest: {sug}" if sug else ""),
                          found=kq.localname, suggestion=sug))
            continue
        i, d = hit
        seen[d["name"]] += 1
        if shape["compositor"] == "sequence":
            if i < last:
                out.append(_f("ORDER", kp, f"out of sequence order (contract puts it before "
                              f"{decl[last]['name']})"))
            last = max(last, i)
        if d["max"] != "unbounded" and seen[d["name"]] > int(d["max"] or 1):
            out.append(_f("TOO_MANY", kp, f"occurs more than maxOccurs={d['max']}"))
        _check_children(k, d["type"], c, kp, out, depth + 1)
    for d in decl:
        if d["min"] >= 1 and not seen[d["name"]]:
            out.append(_f("MISSING_REQUIRED", f"{path}/{d['name']}", "required by the contract, absent",
                          expected=d["name"], expected_ns=d["ns"]))


def check_tree(root, info: dict, c: dict | None) -> tuple[dict, list[dict]]:
    found = []
    env_ns = etree.QName(root).namespace or ""
    summary = {"soap": ENV.get(env_ns, ""), "operation": "", "op_ns": "", "wrapper": info.get("wrapper", "xml")}
    if local(root.tag) != "Envelope" or env_ns not in ENV:
        found.append(_f("NOT_SOAP", local(root.tag), f"root is {{{env_ns}}}{local(root.tag)}, not a SOAP Envelope"))
        return summary, found
    body = root.find(f"{{{env_ns}}}Body")
    if body is None:
        found.append(_f("EMPTY_BODY", "Envelope", "no SOAP Body"))
        return summary, found
    payload = [k for k in body if isinstance(k.tag, str)]
    if not payload:
        found.append(_f("EMPTY_BODY", "Body", "SOAP Body has no element"))
        return summary, found
    op_el = payload[0]
    oq = etree.QName(op_el)
    summary.update(operation=oq.localname, op_ns=oq.namespace or "")
    if c is None:
        return summary, found
    by_in = _ops_by_input(c)
    key = qn(oq.namespace or "", oq.localname)
    opname = by_in.get(key)
    elem = c["elements"].get(key)
    if elem is None:
        same_local = [q for q in c["elements"] if split(q)[1] == oq.localname]
        if same_local:
            q = same_local[0]
            found.append(_f("NAMESPACE", oq.localname, f"operation element in namespace '{oq.namespace or ''}', "
                            f"contract expects '{split(q)[0]}'", found_ns=oq.namespace or "", expected_ns=split(q)[0]))
            elem, opname, key = c["elements"][q], by_in.get(q), q
        else:
            sug = _near(oq.localname, [split(q)[1] for q in by_in] or [split(q)[1] for q in c["elements"]])
            found.append(_f("UNKNOWN_OPERATION", oq.localname, "no operation or element with this name in the "
                            "contract" + (f"; closest: {sug}" if sug else ""), found=oq.localname, suggestion=sug))
            return summary, found
    want = c["operations"].get(opname or "", {}).get("soap") or ""
    if want and summary["soap"] and want != summary["soap"]:
        found.append(_f("SOAP_VERSION", "Envelope", f"SOAP {summary['soap']} envelope, contract binding is SOAP {want}"))
    sa = info.get("headers", {}).get("soapaction")
    exp_sa = c["operations"].get(opname or "", {}).get("soapAction")
    if sa is not None and exp_sa and sa.strip('"') != exp_sa:
        found.append(_f("SOAPACTION", "header", f"SOAPAction '{sa.strip(chr(34))}' but contract says '{exp_sa}'"))
    _check_children(op_el, elem.get("type", ""), c, oq.localname, found)
    return summary, found


def check_files(paths, c: dict | None) -> list[dict]:
    rows = []
    for f in _files(paths, {".xml", ".txt", ".soap", ".req", ".http", ".log", ".dat", ""}):
        root, info, found = parse_request(f)
        summary = {"soap": "", "operation": "", "op_ns": "", "wrapper": info.get("wrapper", "")}
        if root is not None:
            summary, found = check_tree(root, info, c)
        status = "FAIL" if any(x["severity"] == "error" for x in found) else ("WARN" if found else "PASS")
        rows.append({"file": str(f), "status": status, **summary, "findings": found})
    return rows


# --------------------------------------------------------------------------- diff

def _shape_of(c, typ):
    return c["types"].get(typ, {"children": [], "compositor": "sequence", "any": False})


def diff_contracts(old: dict, new: dict) -> tuple[list[dict], dict]:
    items = []
    m = {"_status": "DRAFT: generated by dgh soap diff. Review every entry against the release notes and "
                    "the new WSDL before using it with dgh soap fix.",
         "namespaces": {}, "operations": {}, "rename": {}, "drop": [], "add": [], "soap_version": ""}
    if old["targetNamespace"] != new["targetNamespace"]:
        items.append({"kind": "WSDL_NAMESPACE", "old": old["targetNamespace"], "new": new["targetNamespace"]})
    oin, nin = _ops_by_input(old), _ops_by_input(new)
    o_ops, n_ops = set(old["operations"]), set(new["operations"])
    pairs = {o: o for o in o_ops & n_ops}
    for o in sorted(o_ops - n_ops):
        cand = _near(o, n_ops - set(pairs.values()))
        if cand:
            pairs[o] = cand
            m["operations"][o] = cand
            items.append({"kind": "OPERATION_RENAMED?", "old": o, "new": cand, "review": True})
        else:
            items.append({"kind": "OPERATION_REMOVED", "old": o})
    for o in sorted(n_ops - set(pairs.values())):
        items.append({"kind": "OPERATION_ADDED", "new": o})
    for o, n in sorted(pairs.items()):
        oo, no = old["operations"][o], new["operations"][n]
        if oo.get("soap") and no.get("soap") and oo["soap"] != no["soap"]:
            items.append({"kind": "SOAP_VERSION", "operation": n, "old": oo["soap"], "new": no["soap"]})
            m["soap_version"] = no["soap"]
        if oo.get("soapAction") != no.get("soapAction"):
            items.append({"kind": "SOAPACTION", "operation": n, "old": oo.get("soapAction"), "new": no.get("soapAction")})
        for oq, nq in zip(oo["input"], no["input"]):
            ons, oname = split(oq)
            nns, nname = split(nq)
            if ons != nns:
                items.append({"kind": "NAMESPACE", "operation": n, "old": ons, "new": nns})
                m["namespaces"][ons] = nns
            if oname != nname:
                items.append({"kind": "WRAPPER_RENAMED", "operation": n, "old": oname, "new": nname})
                m["operations"][oname] = nname
            _diff_type(old, new, old["elements"][oq]["type"], new["elements"][nq]["type"], nname, items, m, 0)
    for e in old.get("endpoints", []):
        if not any(x["location"] == e["location"] for x in new.get("endpoints", [])):
            items.append({"kind": "ENDPOINT", "old": e["location"],
                          "new": ", ".join(x["location"] for x in new.get("endpoints", [])) or "(none in new WSDL)"})
    return items, m


def _diff_type(old, new, ot, nt, path, items, m, depth):
    if depth > 20 or ot == nt and ot.startswith(BUILTIN):
        return
    os_, ns_ = _shape_of(old, ot), _shape_of(new, nt)
    oc = {d["name"]: d for d in os_["children"]}
    nc = {d["name"]: d for d in ns_["children"]}
    removed, added = [k for k in oc if k not in nc], [k for k in nc if k not in oc]
    for r in list(removed):
        cand = _near(r, added)
        if cand:
            items.append({"kind": "ELEMENT_RENAMED?", "path": f"{path}/{r}", "new": cand, "review": True})
            m["rename"][f"{path}/{r}"] = cand
            removed.remove(r)
            added.remove(cand)
            nc_ = nc[cand]
            _diff_type(old, new, oc[r]["type"], nc_["type"], f"{path}/{cand}", items, m, depth + 1)
    for r in removed:
        items.append({"kind": "ELEMENT_REMOVED", "path": f"{path}/{r}"})
        m["drop"].append(f"{path}/{r}")
    for a in added:
        d = nc[a]
        req = d["min"] >= 1
        items.append({"kind": "ELEMENT_ADDED_REQUIRED" if req else "ELEMENT_ADDED_OPTIONAL", "path": f"{path}/{a}"})
        if req:
            idx = [x["name"] for x in ns_["children"]].index(a)
            after = ns_["children"][idx - 1]["name"] if idx else ""
            m["add"].append({"parent": path, "name": a, "after": after, "value": None,
                             "_note": "required in the new contract: set the value (or a team-approved default) "
                                      "before use; null values are not written"})
    for k in oc:
        if k in nc:
            od, nd = oc[k], nc[k]
            if od["ns"] != nd["ns"] and od["ns"] and nd["ns"]:
                m["namespaces"].setdefault(od["ns"], nd["ns"])
            if od["min"] < 1 <= nd["min"]:
                items.append({"kind": "NOW_REQUIRED", "path": f"{path}/{k}"})
            if (od["max"] == "unbounded") != (nd["max"] == "unbounded"):
                items.append({"kind": "CARDINALITY", "path": f"{path}/{k}", "old": od["max"], "new": nd["max"]})
            if od["type"].startswith(BUILTIN) or nd["type"].startswith(BUILTIN):
                if od["type"] != nd["type"]:
                    items.append({"kind": "TYPE", "path": f"{path}/{k}", "old": od["type"], "new": nd["type"]})
            else:
                _diff_type(old, new, od["type"], nd["type"], f"{path}/{k}", items, m, depth + 1)
    if os_["compositor"] == ns_["compositor"] == "sequence":
        common_o = [d["name"] for d in os_["children"] if d["name"] in nc]
        common_n = [d["name"] for d in ns_["children"] if d["name"] in oc]
        if common_o != common_n:
            items.append({"kind": "ORDER", "path": path, "old": " ".join(common_o), "new": " ".join(common_n)})


# --------------------------------------------------------------------------- fix

def _path_match(pattern: str, path: list[str]) -> bool:
    if "/" not in pattern:
        return path[-1] == pattern
    pp = pattern.split("/")
    if len(pp) != len(path):
        return False
    return all(a == "*" or a == b for a, b in zip(pp, path))


def _rebuild(el, nsmap_fn, parent_nsmap=None):
    """Copy of `el` with every namespace URI passed through nsmap_fn, keeping prefixes."""
    own = {p: u for p, u in el.nsmap.items() if (parent_nsmap or {}).get(p) != u}
    q = etree.QName(el)
    new = etree.Element(qn(nsmap_fn(q.namespace or ""), q.localname),
                        nsmap={p: nsmap_fn(u) for p, u in own.items()})
    for k, v in el.attrib.items():
        aq = etree.QName(k)
        new.set(qn(nsmap_fn(aq.namespace or "") if aq.namespace else "", aq.localname), v)
    new.text = el.text
    new.tail = el.tail
    for ch in el:
        if isinstance(ch.tag, str):
            new.append(_rebuild(ch, nsmap_fn, el.nsmap))
        else:
            new.append(deepcopy(ch))
    return new


def apply_map(root, m: dict, c: dict | None) -> tuple[etree._Element, list[str]]:
    changes = []
    nsm = m.get("namespaces") or {}
    want = m.get("soap_version") or ""
    env_ns = etree.QName(root).namespace or ""
    if want and ENV.get(env_ns) and ENV[env_ns] != want:
        nsm = dict(nsm)
        nsm[env_ns] = ENV12 if want == "1.2" else ENV11
        changes.append(f"envelope SOAP {ENV[env_ns]} -> {want}")
    hits = Counter()

    def fn(u):
        if u in nsm:
            hits[u] += 1
            return nsm[u]
        return u
    root = _rebuild(root, fn)
    for u, n in hits.items():
        if u not in ENV:
            changes.append(f"namespace {u} -> {nsm[u]} ({n} element(s))")
    env_ns = etree.QName(root).namespace or ""
    body = root.find(f"{{{env_ns}}}Body")
    if body is None:
        return root, changes
    payload = [k for k in body if isinstance(k.tag, str)]
    if not payload:
        return root, changes
    op = payload[0]
    ops = m.get("operations") or {}
    oq = etree.QName(op)
    if oq.localname in ops:
        op.tag = qn(oq.namespace or "", ops[oq.localname])
        changes.append(f"operation {oq.localname} -> {ops[oq.localname]}")
    old_op = oq.localname

    def walk(el, path):
        yield el, path
        for k in el:
            if isinstance(k.tag, str):
                yield from walk(k, path + [local(k.tag)])

    def matches(pattern, path):
        return _path_match(pattern, path) or _path_match(pattern, [old_op] + path[1:])
    for pat, newname in (m.get("rename") or {}).items():
        for el, path in list(walk(op, [local(op.tag)])):
            if el is not op and matches(pat, path):
                ns = etree.QName(el).namespace or ""
                el.tag = qn(ns, newname)
                changes.append(f"rename {'/'.join(path)} -> {newname}")
    for pat in m.get("drop") or []:
        for el, path in list(walk(op, [local(op.tag)])):
            if el is not op and matches(pat, path) and el.getparent() is not None:
                _remove_keep_tail(el)
                changes.append(f"drop {'/'.join(path)}")
    for add in m.get("add") or []:
        if add.get("value") is None:
            continue
        for el, path in list(walk(op, [local(op.tag)])):
            if matches(add["parent"], path) and not any(local(k.tag) == add["name"] for k in el if isinstance(k.tag, str)):
                ns = _child_ns(el, add["name"], c)
                new = etree.Element(qn(ns, add["name"]))
                new.text = str(add["value"])
                kids = [k for k in el if isinstance(k.tag, str)]
                anchor = next((k for k in kids if local(k.tag) == add.get("after")), None)
                if anchor is not None:
                    new.tail = anchor.tail
                    anchor.addnext(new)
                elif kids:
                    new.tail = el.text if el.text and not el.text.strip() else kids[0].tail
                    el.insert(el.index(kids[0]), new)
                else:
                    el.append(new)
                changes.append(f"add {'/'.join(path)}/{add['name']}")
    if m.get("reorder") and c is not None:
        changes += _reorder(op, c)
    return root, changes


def _remove_keep_tail(el):
    par = el.getparent()
    prev = el.getprevious()
    # drop the indentation that belonged to the removed element
    if prev is not None:
        prev.tail = el.tail if el.tail is not None else prev.tail
    else:
        par.text = el.tail if el.tail is not None else par.text
    par.remove(el)


def _child_ns(parent, name, c):
    if c is not None:
        pq = etree.QName(parent)
        for q, e in c["elements"].items():
            if split(q)[1] == pq.localname:
                for d in c["types"].get(e.get("type", ""), {}).get("children", []):
                    if d["name"] == name:
                        return d["ns"]
    sib = [k for k in parent if isinstance(k.tag, str)]
    return (etree.QName(sib[0]).namespace or "") if sib else (etree.QName(parent).namespace or "")


def _reorder(op, c) -> list[str]:
    changes = []
    by_in = {split(q)[1]: e for q, e in c["elements"].items()}

    def go(el, typ, path):
        shape = c["types"].get(typ)
        if not shape or shape["compositor"] != "sequence":
            return
        order = {d["name"]: i for i, d in enumerate(shape["children"])}
        kids = [k for k in el if isinstance(k.tag, str)]
        want = sorted(kids, key=lambda k: order.get(local(k.tag), len(order)))
        if [id(k) for k in want] != [id(k) for k in kids]:
            tails = [k.tail for k in kids]
            for k in kids:
                el.remove(k)
            for k, t in zip(want, tails):
                k.tail = t
                el.append(k)
            changes.append(f"reorder {path}")
        for k in want:
            d = next((d for d in shape["children"] if d["name"] == local(k.tag)), None)
            if d:
                go(k, d["type"], f"{path}/{local(k.tag)}")
    e = by_in.get(local(op.tag))
    if e:
        go(op, e.get("type", ""), local(op.tag))
    return changes


_MASK = re.compile(r">([^<]+)<")


def _mask(line: str) -> str:
    return _MASK.sub(lambda mm: ">…<" if mm.group(1).strip() else mm.group(0), line)


def fix_files(paths, m: dict, out: Path, c: dict | None, raw_diff=False) -> list[dict]:
    outr = out.resolve()
    for p in map(Path, paths):
        src = (p if p.is_dir() else p.parent).resolve()
        if outr == src or src in outr.parents:
            raise ValueError(f"--out {out} is the source folder (or inside it); choose a new folder")
    srcs = list(_files(paths, {".xml", ".txt", ".soap", ".req", ".http", ".dat", ""}))
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    names = Counter(f.name for f in srcs)
    for f in srcs:
        raw = f.read_bytes()
        root, info, found = parse_request(f)
        row = {"file": str(f), "sha256_in": sha(raw), "out": "", "sha256_out": "", "changes": 0,
               "before": "", "after": "", "detail": ""}
        if root is None:
            row.update(before="FAIL", after="NOT FIXED", detail=found[0]["message"])
            rows.append(row)
            continue
        if c is not None:
            row["before"] = "FAIL" if any(x["severity"] == "error" for x in check_tree(root, info, c)[1]) else "PASS"
        new_root, changes = apply_map(root, m, c)
        name = f.name if names[f.name] == 1 else f"{f.parent.name}__{f.name}"
        name = name if name.lower().endswith(".xml") else name + ".xml"
        decl = b'<?xml version="1.0" encoding="UTF-8"?>\n'
        data = decl + etree.tostring(new_root, encoding="UTF-8")
        dst = out / name
        dst.write_bytes(data)
        orig_xml, _ = extract_envelope(raw)
        a = orig_xml.decode("utf-8", "replace").splitlines()
        b_ = data.decode("utf-8").splitlines()
        d = list(difflib.unified_diff(a, b_, f"a/{f.name}", f"b/{name}", lineterm="", n=1))
        if not raw_diff:
            d = [_mask(x) if x[:1] in "+- " and not x.startswith(("+++", "---")) else x for x in d]
        (out / (name + ".diff")).write_text("\n".join(d) + "\n", encoding="utf-8")
        row.update(out=str(dst), sha256_out=sha(data), changes=len(changes), detail="; ".join(changes))
        if c is not None:
            r2 = etree.fromstring(data)
            left = check_tree(r2, {"headers": {}}, c)[1]
            errs = [x for x in left if x["severity"] == "error"]
            row["after"] = "PASS" if not left else ("WARN" if not errs else "STILL FAILING: " + "; ".join(
                f"{x['code']} {x['path']}" for x in errs[:5]))
        rows.append(row)
    with open(out / "fix-manifest.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["file"])
        w.writeheader()
        w.writerows(rows)
    (out / "map-used.json").write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
    return rows


# --------------------------------------------------------------------------- logscan

def _qre(g: str) -> str:
    return r"\{(?P<" + g + r"_ns>[^}]*)\}(?P<" + g + r">[\w.-]+)"


LOG_PATTERNS = [
    ("WRAPPER_MISMATCH", "contract",
     re.compile(r"Unexpected wrapper element " + _qre("found") + r" found\.\s+Expected "
                + _qre("exp"))),
    ("UNEXPECTED_ELEMENT", "contract",
     re.compile(r'unexpected element \(uri:"(?P<found_ns>[^"]*)", local:"(?P<found>[^"]+)"\)\.\s*Expected elements '
                r'are (?P<expected>.+?)(?:,?\s*$|\s+at\s)')),
    ("NO_DISPATCH", "contract", re.compile(r"Cannot find dispatch method for " + _qre("found"))),
    ("PART_NOT_RECOGNIZED", "contract",
     re.compile(r"Message part " + _qre("found") + r" was not recognized")),
    ("NO_SUCH_OPERATION", "contract", re.compile(r"(?:No such operation|Operation not found)[: ]+'?(?P<found>[\w.{}:/-]+)")),
    ("SOAPACTION", "contract", re.compile(r"(?:SOAPAction|soapaction)\b.{0,60}(?:does not match|not found|unknown|"
                                          r"is not recognized)", re.I)),
    ("SOAP_VERSION", "contract",
     re.compile(r"(?:VersionMismatch|Unsupported Content-Type: (?P<ct>[\w/+-]+)|Invalid SOAP 1\.\d|"
                r"(?:application/soap\+xml|text/xml).{0,40}(?:not supported|415))", re.I)),
    ("UNMARSHAL", "contract", re.compile(r"(?:Unmarshall?ing Error|(?:javax|jakarta)\.xml\.bind\.UnmarshalException)"
                                         r"[:\s-]*(?P<msg>.{0,200})")),
    ("NOT_FOUND_ENDPOINT", "endpoint",
     re.compile(r"(?:SRVE0190E: File not found: (?P<url>\S+)|\b404\b.{0,120}?(?P<url2>/\S*(?:service|Service|ws|soap|xFramework|xpression)\S*))")),
    ("HTTP_5XX", "endpoint",
     re.compile(r"\b(?:HTTP/1\.[01] |status(?: code)?[ =:]+|response code[ =:]+)(?P<status>5\d\d)\b", re.I)),
    ("SOAP_FAULT", "fault",
     re.compile(r"<(?:[\w-]+:)?(?:faultstring|Text)\b[^>]*>(?P<msg>[^<]{1,300})<", re.I)),
    ("SOAP_FAULT", "fault",
     re.compile(r"(?:SOAPFaultException|soap(?:env)?:Fault|javax\.xml\.ws\.soap\.SOAPFaultException|"
                r"jakarta\.xml\.ws\.soap\.SOAPFaultException)[:\s]*(?P<msg>.{0,200})")),
    ("AUTH", "security", re.compile(r"(?:\b401\b.{0,60}(?:Unauthorized|service)|WSS\d+E|Security header|"
                                    r"SECJ\d+E|CWWKS\d+E)")),
    ("CLASSPATH", "environment",
     re.compile(r"(?:NoClassDefFoundError|ClassNotFoundException)[:\s]+(?P<cls>(?:javax|jakarta|org\.apache\.cxf|"
                r"com\.sun\.xml|org\.jdom)[\w.$]*)")),
]
_TS = re.compile(r"^\[?(?P<ts>\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}|\d{1,2}/\d{1,2}/\d{2,4},? \d{1,2}:\d{2}:\d{2})")
_EXP_Q = re.compile(r"<\{(?P<ns>[^}]*)\}(?P<n>[\w.-]+)>")


def _iso(ts: str) -> str:
    """Liberty writes [12/21/26, 10:15:02:120 EST]; xBatch writes 2026-12-21 10:15:02. Both -> ISO."""
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4}),? (\d{1,2}):(\d{2}):(\d{2})", ts)
    if not m:
        return ts.replace("T", " ")
    mo, d, y, h, mi, se = m.groups()
    y = ("20" + y) if len(y) == 2 else y
    return f"{y}-{int(mo):02d}-{int(d):02d} {int(h):02d}:{mi}:{se}"


def logscan(paths, since: str = "", extract: Path | None = None, context: int = 60) -> dict:
    findings = []
    extracted = []
    if extract:
        extract.mkdir(parents=True, exist_ok=True)
    for f in _files(paths):
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        lines = text.splitlines()
        pending_env = []  # (line no, path) of envelopes waiting for a fault in the next `context` lines
        for i, line in enumerate(lines, 1):
            tsm = _TS.match(line)
            ts = _iso(tsm.group("ts")) if tsm else ""
            if since and ts and ts[:10] < since[:10]:
                continue
            if extract is not None and re.search(r"<(?:[\w.-]+:)?Envelope\b", line):
                m_env = re.search(r"<(?:[\w.-]+:)?Envelope\b.*</(?:[\w.-]+:)?Envelope\s*>", line)
                if m_env:
                    dst = extract / f"{f.stem}-L{i}.xml"
                    dst.write_text(m_env.group(0), encoding="utf-8")
                    rec = {"file": str(f), "line": i, "ts": ts, "out": str(dst), "fault": ""}
                    extracted.append(rec)
                    pending_env.append(rec)
            for kind, layer, rx in LOG_PATTERNS:
                mm = rx.search(line)
                if not mm:
                    continue
                g = {k: (v.rstrip(".") if k in ("found", "exp") else v) for k, v in mm.groupdict().items() if v}
                if kind == "UNEXPECTED_ELEMENT" and "expected" in g:
                    g["expected_q"] = [qn(x.group("ns"), x.group("n")) for x in _EXP_Q.finditer(g["expected"])]
                    g.pop("expected")
                if "msg" in g:
                    g["msg"] = _scrub(g["msg"])
                if "url2" in g:
                    g["url"] = g.pop("url2")
                findings.append({"kind": kind, "layer": layer, "file": str(f), "line": i, "ts": ts, **g})
                for rec in pending_env:
                    if not rec["fault"] and 0 < i - rec["line"] <= context:
                        rec["fault"] = kind
                break
            pending_env = [r for r in pending_env if i - r["line"] <= context]
    clusters = defaultdict(list)
    for x in findings:
        key = (x["kind"], x.get("found_ns", ""), x.get("found", ""), x.get("exp_ns", ""), x.get("exp", ""),
               x.get("url", "").split("?")[0], x.get("cls", ""), (x.get("msg", "") or "")[:80])
        clusters[key].append(x)
    out = []
    for key, xs in sorted(clusters.items(), key=lambda kv: -len(kv[1])):
        x = xs[0]
        out.append({"kind": x["kind"], "layer": x["layer"], "count": len(xs),
                    "first": f"{Path(x['file']).name}:{x['line']}", "first_ts": x["ts"],
                    "last": f"{Path(xs[-1]['file']).name}:{xs[-1]['line']}", "last_ts": xs[-1]["ts"],
                    **{k: v for k, v in x.items() if k not in ("kind", "layer", "file", "line", "ts")}})
    return {"clusters": out, "map_hints": map_hints(findings), "extracted": extracted,
            "files": len({x["file"] for x in findings})}


def _scrub(s: str) -> str:
    """Keep a fault message's shape, not its data: long digit runs and quoted values are masked."""
    s = re.sub(r"\d{6,}", "#", s)
    s = re.sub(r"'[^']{12,}'", "'…'", s)
    return s.strip()[:200]


def map_hints(findings) -> dict:
    """Mapping entries implied by the server's own messages (CXF/JAXB name the expected element)."""
    m = {"_status": "HINTS from server fault messages (dgh soap logscan). Confirm against the new WSDL.",
         "namespaces": {}, "operations": {}, "rename": {}}
    for x in findings:
        if x["kind"] == "WRAPPER_MISMATCH":
            if x.get("found_ns") != x.get("exp_ns"):
                m["namespaces"][x.get("found_ns", "")] = x.get("exp_ns", "")
            if x.get("found") != x.get("exp"):
                m["operations"][x["found"]] = x["exp"]
        elif x["kind"] == "UNEXPECTED_ELEMENT" and x.get("expected_q"):
            exp = x["expected_q"]
            same = [q for q in exp if split(q)[1] == x["found"]]
            if same:
                if split(same[0])[0] != x.get("found_ns", ""):
                    m["namespaces"][x.get("found_ns", "")] = split(same[0])[0]
            else:
                cand = _near(x["found"], [split(q)[1] for q in exp])
                if cand:
                    m["rename"][x["found"]] = cand
    return m


# --------------------------------------------------------------------------- callers

_STD = re.compile(r"//(?:schemas\.xmlsoap\.org|www\.w3\.org|docs\.oasis-open\.org|schemas\.microsoft\.com)/")
TEXT_EXT = {".java", ".cs", ".vb", ".js", ".ts", ".py", ".ps1", ".bat", ".cmd", ".sh", ".xml", ".xsl", ".xslt",
            ".wsdl", ".xsd", ".properties", ".config", ".json", ".yaml", ".yml", ".toml", ".ini", ".txt", ".sql",
            ".cfg", ".conf", ".groovy", ".kt", ".scala", ".jsp", ".aspx", ".asmx", ".svc", ".route", ".pfr", ""}
_URL = re.compile(r"https?://[\w.-]+(?::\d+)?/[\w./-]*(?:xFramework|xpression|xPression|services|Services|ws|soap)"
                  r"[\w./?=&-]*")


def callers(paths, c: dict | None, extra_terms=(), max_mb=20) -> list[dict]:
    terms = []
    if c is not None:
        terms.append(("namespace", c["targetNamespace"]))
        for q in c["elements"]:
            ns = split(q)[0]
            if ns and ("namespace", ns) not in terms:
                terms.append(("namespace", ns))
        for name, o in c["operations"].items():
            terms.append(("operation", name))
            if o.get("soapAction"):
                terms.append(("soapAction", o["soapAction"]))
        for e in c.get("endpoints", []):
            path = re.sub(r"^https?://[^/]+", "", e["location"])
            if path:
                terms.append(("endpoint-path", path))
    terms += [("term", t) for t in extra_terms]
    rx_terms = [(k, t, re.compile(r"(?<![\w])" + re.escape(t) + r"(?![\w])")) for k, t in terms if t]
    rows = []
    for f in _files(paths):
        if f.suffix.lower() not in TEXT_EXT or f.stat().st_size > max_mb * 1024 * 1024:
            continue
        if any(part in (".git", "node_modules", "target", "bin", "obj", "__pycache__") for part in f.parts):
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "\0" in text[:2048]:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for mu in _URL.finditer(line):
                if _STD.search(mu.group(0)):
                    continue
                rows.append({"file": str(f), "line": i, "kind": "endpoint-url", "match": mu.group(0)})
            for k, t, rx in rx_terms:
                if rx.search(line):
                    rows.append({"file": str(f), "line": i, "kind": k, "match": t})
    return rows


# --------------------------------------------------------------------------- CLI

def _out_json(obj, a):
    print(json.dumps(obj, indent=1, ensure_ascii=False))


def cmd_contract(a) -> int:
    c = build_contract(Path(a.wsdl))
    Path(a.out).write_text(json.dumps(c, indent=1) + "\n", encoding="utf-8")
    print(f"contract {a.out}: namespace {c['targetNamespace']}, {len(c['operations'])} operation(s), "
          f"{len(c['types'])} type(s), {len(c['endpoints'])} endpoint(s)")
    for name, o in sorted(c["operations"].items()):
        print(f"  {name:40} in={','.join(split(q)[1] for q in o['input']) or '-':30} SOAP {o['soap'] or '?'}"
              f"  action={o['soapAction'] or '-'}")
    for e in c["endpoints"]:
        print(f"  endpoint {e['location']} (SOAP {e['soap']})")
    if c["unresolved_imports"]:
        print("  WARNING unresolved schema imports (save them beside the WSDL with the same file name): "
              + ", ".join(c["unresolved_imports"]))
        return 1
    return 0


def cmd_diff(a) -> int:
    old, new = load_contract(a.old), load_contract(a.new)
    for c in (old, new):
        if c.get("unresolved_imports"):
            print(f"dgh soap diff: {c['source']} has unresolved schema imports "
                  f"({', '.join(c['unresolved_imports'])}); save them beside the WSDL and rebuild the contract. "
                  "A diff without them reports every element as removed.", file=sys.stderr)
            return 2
    items, m = diff_contracts(old, new)
    if a.map:
        Path(a.map).write_text(json.dumps(m, indent=1) + "\n", encoding="utf-8")
    if a.json:
        _out_json({"items": items, "map": m}, a)
    else:
        print(f"contract diff {old['source']} -> {new['source']}: {len(items)} change(s)")
        for it in items:
            rest = "  ".join(f"{k}={v}" for k, v in it.items() if k not in ("kind", "review"))
            print(f"  {it['kind']:24} {rest}" + ("   [review]" if it.get("review") else ""))
        if a.map:
            print(f"draft map: {a.map} (review it; required additions have value null until you set them)")
    breaking = [i for i in items if i["kind"] not in ("OPERATION_ADDED", "ELEMENT_ADDED_OPTIONAL")]
    return 1 if breaking else 0


def cmd_check(a) -> int:
    c = load_contract(a.contract) if a.contract else None
    rows = check_files(a.paths, c)
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["file", "status", "soap", "operation", "op_ns", "wrapper", "code", "severity", "path", "message"])
            for r in rows:
                for x in r["findings"] or [{"code": "", "severity": "", "path": "", "message": ""}]:
                    w.writerow([r["file"], r["status"], r["soap"], r["operation"], r["op_ns"], r["wrapper"],
                                x["code"], x["severity"], x["path"], x["message"]])
    if a.json:
        _out_json(rows, a)
    else:
        st = Counter(r["status"] for r in rows)
        print(f"soap check: {len(rows)} file(s)  PASS {st['PASS']}  WARN {st['WARN']}  FAIL {st['FAIL']}"
              + ("" if c else "  (no --contract: envelope and census only)"))
        census = Counter((r["soap"], r["op_ns"], r["operation"]) for r in rows)
        for (v, ns, op), n in census.most_common():
            print(f"  {n:5}  SOAP {v or '?'}  {{{ns}}}{op}")
        codes = Counter((x["code"], x["path"]) for r in rows for x in r["findings"])
        for (code, path), n in codes.most_common(a.top):
            ex = next(x for r in rows for x in r["findings"] if x["code"] == code and x["path"] == path)
            print(f"  {n:5}  {code:20} {path}  {ex['message']}")
        if a.out:
            print(f"detail: {a.out}")
    return 1 if any(r["status"] == "FAIL" for r in rows) else 0


def cmd_logscan(a) -> int:
    r = logscan(a.paths, a.since or "", Path(a.extract) if a.extract else None)
    if a.map:
        Path(a.map).write_text(json.dumps(r["map_hints"], indent=1) + "\n", encoding="utf-8")
    if a.json:
        _out_json(r, a)
        return 1 if r["clusters"] else 0
    print(f"soap logscan: {sum(x['count'] for x in r['clusters'])} finding(s) in {len(r['clusters'])} cluster(s) "
          f"across {r['files']} file(s)")
    for x in r["clusters"][:a.top]:
        what = " ".join(f"{k}={v}" for k, v in x.items()
                        if k not in ("kind", "layer", "count", "first", "first_ts", "last", "last_ts"))
        print(f"  {x['count']:5}  {x['layer']:11} {x['kind']:20} {x['first_ts'] or '-':19}  {x['first']}  {what[:160]}")
    h = r["map_hints"]
    if any(h[k] for k in ("namespaces", "operations", "rename")):
        print("  map hints from the server's own messages:")
        for k in ("namespaces", "operations", "rename"):
            for o, n in h[k].items():
                print(f"    {k:10} {o or '(none)'} -> {n}")
        if a.map:
            print(f"  written: {a.map}")
    if r["extracted"]:
        nf = sum(1 for e in r["extracted"] if e["fault"])
        print(f"  extracted {len(r['extracted'])} logged envelope(s) to {a.extract} ({nf} followed by a fault "
              f"within 60 lines). They hold real data: keep them in the evidence folder.")
    return 1 if r["clusters"] else 0


def cmd_fix(a) -> int:
    m = json.loads(Path(a.map).read_text(encoding="utf-8"))
    if a.contract and not a.no_reorder:
        m["reorder"] = True  # sequence order from the contract: moves elements, never changes values
    c = load_contract(a.contract) if a.contract else None
    rows = fix_files(a.paths, m, Path(a.out), c, a.raw_diff)
    st = Counter((r["before"], r["after"].split(":")[0]) for r in rows)
    print(f"soap fix: {len(rows)} file(s) -> {a.out}  (originals untouched; masked diffs; fix-manifest.csv)")
    for (b, af), n in st.most_common():
        print(f"  {n:5}  before {b or '?':5} after {af or '(no contract)'}")
    for r in rows[:a.top]:
        print(f"  {Path(r['file']).name}: {r['changes']} change(s) -> {r['after'] or '-'}")
    nulls = [x for x in m.get("add", []) if x.get("value") is None]
    if nulls:
        print(f"  NOTE {len(nulls)} required addition(s) in the map have value null and were not written: "
              + ", ".join(f"{x['parent']}/{x['name']}" for x in nulls))
    return 1 if any(r["after"].startswith(("STILL", "NOT")) for r in rows) else 0


def cmd_callers(a) -> int:
    c = load_contract(a.contract) if a.contract else None
    rows = callers(a.paths, c, a.term or [])
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["file", "line", "kind", "match"])
            w.writeheader()
            w.writerows(rows)
    if a.json:
        _out_json(rows, a)
        return 0
    byfile = Counter(r["file"] for r in rows)
    kinds = Counter((r["kind"], r["match"]) for r in rows)
    print(f"soap callers: {len(rows)} reference(s) in {len(byfile)} file(s)")
    for (k, mt), n in kinds.most_common(a.top):
        print(f"  {n:5}  {k:14} {mt}")
    for f, n in byfile.most_common(a.top):
        print(f"  {n:5}  {f}")
    if a.out:
        print(f"detail: {a.out}")
    return 0


def register(sub) -> None:
    s0 = sub.add_parser("soap", help="web-service contract drift (4.6 -> 23.x): contract, diff, check, logscan, "
                        "fix, callers").add_subparsers(dest="soapcmd", required=True)
    s = s0.add_parser("contract", help="WSDL (+ local XSD imports) -> contract.json")
    s.add_argument("wsdl")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_contract)
    s = s0.add_parser("diff", help="old vs new contract (WSDL or contract.json): impact list + draft map.json")
    s.add_argument("old")
    s.add_argument("new")
    s.add_argument("--map", help="write a DRAFT map.json for dgh soap fix")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_diff)
    s = s0.add_parser("check", help="request files (XML, HTTP dumps, MTOM) against a contract")
    s.add_argument("paths", nargs="+")
    s.add_argument("--contract", help="contract.json or WSDL; without it: envelope check and census only")
    s.add_argument("--out", help="CSV with one row per finding")
    s.add_argument("--top", type=int, default=25)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_check)
    s = s0.add_parser("logscan", help="SOAP/JAX-WS/CXF/JAXB faults in logs, clustered, with map hints")
    s.add_argument("paths", nargs="+")
    s.add_argument("--since", help="YYYY-MM-DD: skip earlier timestamped lines")
    s.add_argument("--map", help="write the map hints to this JSON file")
    s.add_argument("--extract", help="folder: write each logged SOAP envelope to a file (real data: evidence only)")
    s.add_argument("--top", type=int, default=30)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_logscan)
    s = s0.add_parser("fix", help="apply a reviewed map.json to request files: new files, masked diffs, manifest")
    s.add_argument("paths", nargs="+")
    s.add_argument("--map", required=True)
    s.add_argument("--out", required=True, help="new folder (never the source folder)")
    s.add_argument("--contract", help="re-check each repaired file against this contract")
    s.add_argument("--no-reorder", action="store_true", help="with --contract, keep the original child order "
                   "(default: put children in the contract's sequence order)")
    s.add_argument("--raw-diff", action="store_true", help="keep values in the .diff files (default: masked)")
    s.add_argument("--top", type=int, default=20)
    s.set_defaults(fn=cmd_fix)
    s = s0.add_parser("callers", help="code and config that call the services: endpoints, namespaces, operations")
    s.add_argument("paths", nargs="+")
    s.add_argument("--contract", help="old (4.6) contract: its namespaces, operations and endpoint paths are the terms")
    s.add_argument("--term", action="append", help="extra literal term (repeatable)")
    s.add_argument("--out", help="CSV file, line, kind, match")
    s.add_argument("--top", type=int, default=25)
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_callers)


if __name__ == "__main__":  # pragma: no cover
    from . import cli
    sys.exit(cli.main(["soap"] + sys.argv[1:]))
