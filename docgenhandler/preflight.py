"""Pre-flight and output checks for policy XML (rebuild of the xpkit command set).

xpkit's source was not in the supplied export, only its README, config, samples and
tests, so this module re-implements the documented behaviour on top of lxml:

  validate   parser-safety (BOM, DOCTYPE, entities, control chars, JAXP limits), XSD,
             required paths, typed fields, unique keys, XPath business rules, code page
  profile    structural fingerprint per element path; profile-diff finds drift
  infer_xsd  a permissive shape XSD built from real samples
  normalize  clean UTF-8 copies (BOM, decl, EOL, DOCTYPE, control chars, pretty, c14n)
  split      one file per record, wrapper kept so each piece still validates
  mask       deterministic pseudonymisation with a secret salt
  transform  XSLT 1.0
  diff       semantic XML diff (ignore paths, sort children, numeric tolerance, value rules)
  verify     pair two output folders and compare by type (xml, txt, pdf, other)
  manifest   SHA-256 evidence manifests
  regress    validate + verify in one run with JSON, JUnit and HTML reports

Configuration is JSON (xpkit.config.json compatible) or TOML. Finding codes are stable;
`dgh pf explain CODE` describes each one.
"""
from __future__ import annotations

import codecs
import datetime as dt
import hashlib
import hmac
import html
import json
import re
import shutil
import subprocess
import tomllib
from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from lxml import etree

CODES = {
    "XP001": ("error", "Not well-formed XML. The 23.4 parser will reject the file."),
    "XP002": ("warning", "UTF-8 byte order mark present. Most parsers accept it; some batch readers and "
                         "string comparisons do not. `normalize` removes it."),
    "XP003": ("error", "Bytes do not decode with the declared or expected encoding."),
    "XP004": ("error", "DOCTYPE present. Secure-processing JAXP on the 23.4 stack can refuse or ignore it. "
                       "`normalize --strip-doctype` removes it."),
    "XP005": ("error", "ENTITY declaration or external entity reference (XXE risk, refused by secure parsers)."),
    "XP006": ("error", "C0 control character (other than tab, LF, CR), typical of mainframe extracts."),
    "XP007": ("error", "Element has more attributes than jdk_limits.elementAttributeLimit."),
    "XP008": ("error", "Nesting depth exceeds validate.max_depth."),
    "XP009": ("error", "Element or attribute name longer than jdk_limits.maxXMLNameLimit."),
    "XP010": ("error", "XSD validation error."),
    "XP011": ("warning", "XSD uses maxOccurs above jdk_limits.maxOccurLimit (enforced under secure processing)."),
    "XP012": ("error", "Required XPath missing or empty in a record."),
    "XP013": ("error", "Field value does not match its declared type or format."),
    "XP014": ("error", "Field value longer than max_length (for example the 50-character Scanline, CORE-731)."),
    "XP015": ("error", "Field value not in the enum list."),
    "XP016": ("error", "Duplicate key value."),
    "XP017": ("error", "Root element or root namespace differs from validate.root / root_namespace."),
    "XP018": ("error", "File larger than validate.max_file_mb."),
    "XP019": ("warning", "Record has no id at record_id_xpath; findings use its position instead."),
    "XP020": ("error", "Business rule (XPath assertion) failed. The rule's level can lower this to a warning."),
    "XP021": ("warning", "Text contains characters the output code page cannot represent."),
    "VF001": ("error", "Output present in the baseline folder only."),
    "VF002": ("error", "Output present in the candidate folder only."),
    "VF003": ("error", "XML output differs after ignore rules, sorting, tolerance and value rules."),
    "VF004": ("error", "Text output differs after ignore_regex."),
    "VF005": ("warning", "Binary output differs by SHA-256 (level set by binary_mismatch_level)."),
    "VF006": ("error", "PDF page count differs."),
    "VF007": ("warning", "PDF font set differs (substitution)."),
    "VF008": ("error", "PDF page text differs after ignore_text_regex."),
    "VF009": ("error", "PDF page size differs."),
    "VF010": ("warning", "PDF not compared in depth: neither pypdf nor Poppler is available."),
    "VF011": ("warning", "PostScript DSC problem: no %!PS-Adobe header, no %%Pages count, or needed fonts differ "
                         "from the baseline. Print vendors (CORE-670) may reject or re-impose such files."),
    "VF012": ("warning", "PostScript not compared in depth: Ghostscript (gswin64c / gs) not found. "
                         "Install it or set [ps] gs in the config; bytes are compared instead."),
    "VF013": ("error", "Text block in a configured [[pdf.regions]] box moved beyond tolerance, or crosses the "
                       "box edge (an envelope window, CORE-671). `dgh pf words` shows positions."),
    "VF014": ("warning", "Region not checked: no word positions (needs Poppler pdftotext or pypdf)."),
    "MF001": ("error", "Manifest: file changed."),
    "MF002": ("error", "Manifest: file missing."),
    "MF003": ("warning", "Manifest: file not in the manifest."),
}

BOM = b"\xef\xbb\xbf"
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
DECL = re.compile(rb"^\s*<\?xml[^>]*encoding=[\"']([A-Za-z0-9._-]+)[\"']")
DOCTYPE = re.compile(r"<!DOCTYPE\b[^>\[]*(\[.*?\])?\s*>", re.S)


@dataclass
class Finding:
    code: str
    message: str
    file: str = ""
    line: int | None = None
    level: str = ""

    def __post_init__(self):
        if not self.level:
            self.level = CODES.get(self.code, ("error", ""))[0]

    def as_dict(self) -> dict:
        return {"code": self.code, "level": self.level, "file": self.file, "line": self.line,
                "message": self.message}

    def __str__(self) -> str:
        where = f"{self.file}:{self.line}" if self.line else self.file
        return f"{self.level:<7} {self.code} {where} {self.message}"


@dataclass
class FileResult:
    path: str
    findings: list[Finding] = field(default_factory=list)
    data: dict = field(default_factory=dict)

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "error"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def as_dict(self) -> dict:
        return {"path": self.path, "ok": self.ok, "data": self.data,
                "findings": [f.as_dict() for f in self.findings]}


# --------------------------------------------------------------------------- config

def load_config(path: Path | str | None) -> dict:
    if not path:
        return {}
    p = Path(path)
    text = p.read_text(encoding="utf-8")
    cfg = tomllib.loads(text) if p.suffix.lower() == ".toml" else json.loads(text)
    cfg["_dir"] = str(p.parent)
    return cfg


def _cfg_path(cfg: dict, value: str | None) -> Path | None:
    if not value:
        return None
    p = Path(value)
    if p.is_absolute() or p.exists():
        return p
    return Path(cfg.get("_dir", ".")) / p


def _ns(cfg: dict) -> dict:
    return dict(cfg.get("namespaces", {}))


# --------------------------------------------------------------------------- parsing

def secure_parser(**kw) -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, **kw)


def sniff(raw: bytes, expected: str | None = None) -> tuple[str, list[Finding]]:
    """Return (text, findings) for parser-layer problems found in the raw bytes."""
    out: list[Finding] = []
    body = raw
    if raw.startswith(BOM):
        out.append(Finding("XP002", "file starts with a UTF-8 BOM", line=1))
        body = raw[3:]
    m = DECL.match(body)
    declared = m.group(1).decode("ascii") if m else None
    enc = declared or expected or "utf-8"
    try:
        text = body.decode(enc)
    except (LookupError, UnicodeDecodeError) as err:
        out.append(Finding("XP003", f"cannot decode as {enc}: {err}"))
        text = body.decode("utf-8", errors="replace")
    if expected and declared and codecs.lookup(declared).name != codecs.lookup(expected).name:
        out.append(Finding("XP003", f"declared encoding {declared} differs from expected {expected}", level="warning"))
    head = text[:20000]
    dm = re.search(r"<!DOCTYPE", head)
    if dm:
        out.append(Finding("XP004", "DOCTYPE declaration present", line=head[:dm.start()].count("\n") + 1))
    if re.search(r"<!ENTITY", head) or re.search(r"SYSTEM\s+[\"'](file|http|ftp)s?:", head, re.I):
        out.append(Finding("XP005", "ENTITY declaration or external entity reference"))
    for i, line in enumerate(text.splitlines(), 1):
        cm = CTRL.search(line)
        if cm:
            out.append(Finding("XP006", f"control character U+{ord(cm.group(0)):04X} at column {cm.start() + 1}", line=i))
            if sum(1 for f in out if f.code == "XP006") >= 20:
                break
    return text, out


def _limits(root: etree._Element, cfg: dict) -> list[Finding]:
    lim = cfg.get("jdk_limits", {})
    attr_lim = int(lim.get("elementAttributeLimit", 10000))
    name_lim = int(lim.get("maxXMLNameLimit", 1000))
    max_depth = int(cfg.get("validate", {}).get("max_depth", 0) or 0)
    out: list[Finding] = []
    for el in root.iter():
        if not isinstance(el.tag, str):
            continue
        if len(el.attrib) > attr_lim:
            out.append(Finding("XP007", f"{len(el.attrib)} attributes on <{etree.QName(el).localname}>", line=el.sourceline))
        for name in [etree.QName(el).localname, *[etree.QName(a).localname for a in el.attrib]]:
            if len(name) > name_lim:
                out.append(Finding("XP009", f"name of length {len(name)}", line=el.sourceline))
        if max_depth:
            depth = sum(1 for _ in el.iterancestors()) + 1
            if depth > max_depth:
                out.append(Finding("XP008", f"depth {depth} > {max_depth}", line=el.sourceline))
                break
    return out


def _xsd_findings(cfg: dict, tree: etree._ElementTree, xsd_path: Path, cache: dict) -> list[Finding]:
    key = str(xsd_path)
    if key not in cache:
        xsd_doc = etree.parse(str(xsd_path), secure_parser())
        cache[key] = etree.XMLSchema(xsd_doc)
        lim = int(cfg.get("jdk_limits", {}).get("maxOccurLimit", 5000))
        cache[key + "#occurs"] = [
            Finding("XP011", f"maxOccurs={v} in {xsd_path.name}", line=e.sourceline)
            for e in xsd_doc.iter() if isinstance(e.tag, str)
            for v in [e.get("maxOccurs")] if v and v.isdigit() and int(v) > lim]
    schema = cache[key]
    out = list(cache[key + "#occurs"])
    if not schema.validate(tree):
        for e in schema.error_log:
            out.append(Finding("XP010", e.message, line=e.line))
    return out


_TYPES = {
    "int": re.compile(r"^[+-]?\d+$"),
    "decimal": re.compile(r"^[+-]?(\d+(\.\d*)?|\.\d+)$"),
    "boolean": re.compile(r"^(true|false|0|1)$", re.I),
}


def check_value(value: str, rule: dict) -> tuple[str, str] | None:
    """Return (code, message) when value breaks the field rule, else None."""
    t = rule.get("type", "string")
    xp = rule.get("xpath", "")
    if rule.get("max_length") and len(value) > int(rule["max_length"]):
        return "XP014", f"'{xp}' length {len(value)} > {rule['max_length']}"
    if t in _TYPES and not _TYPES[t].match(value.strip()):
        return "XP013", f"'{xp}'='{value}' is not a valid {t}"
    if t in ("date", "datetime"):
        fmt = rule.get("format", "%Y-%m-%d" if t == "date" else "%Y-%m-%dT%H:%M:%S")
        try:
            dt.datetime.strptime(value.strip(), fmt)
        except ValueError:
            return "XP013", f"'{xp}'='{value}' is not a valid {t} ({fmt})"
    if t == "regex" and not re.fullmatch(rule["pattern"], value.strip()):
        return "XP013", f"'{xp}'='{value}' does not match {rule['pattern']}"
    if t == "enum" and value.strip() not in rule.get("values", []):
        return "XP015", f"'{xp}'='{value}' not in {rule.get('values')}"
    return None


def _texts(node, xp: str, ns: dict) -> list[tuple[str, int | None]]:
    try:
        res = node.xpath(xp, namespaces=ns)
    except etree.XPathError as err:
        raise ValueError(f"bad XPath {xp!r}: {err}") from err
    if not isinstance(res, list):
        return [(str(res), None)]
    out = []
    for r in res:
        if isinstance(r, etree._Element):
            out.append(("".join(r.itertext()), r.sourceline))
        else:
            parent = r.getparent() if hasattr(r, "getparent") else None
            out.append((str(r), parent.sourceline if parent is not None else None))
    return out


def _records(tree: etree._ElementTree, cfg: dict) -> list[etree._Element]:
    xp = cfg.get("record_xpath")
    if not xp:
        return [tree.getroot()]
    return tree.xpath(xp, namespaces=_ns(cfg))


def _record_id(rec, cfg: dict, i: int) -> tuple[str, bool]:
    xp = cfg.get("record_id_xpath")
    if xp:
        vals = _texts(rec, xp, _ns(cfg))
        if vals and vals[0][0].strip():
            return vals[0][0].strip(), True
    return f"record#{i}", False


def validate_file(path: Path, cfg: dict, seen_keys: dict | None = None, _xsd_cache: dict | None = None) -> FileResult:
    """All pre-flight checks for one file. seen_keys spans files when unique_scope = 'run'."""
    path = Path(path)
    res = FileResult(str(path))
    v = cfg.get("validate", {})
    ns = _ns(cfg)
    raw = path.read_bytes()
    if v.get("max_file_mb") and len(raw) > float(v["max_file_mb"]) * 1024 * 1024:
        res.findings.append(Finding("XP018", f"{len(raw) / 1048576:.1f} MB"))
    text, found = sniff(raw, v.get("expected_encoding"))
    res.findings += found
    try:
        body = raw[3:] if raw.startswith(BOM) else raw
        tree = etree.ElementTree(etree.fromstring(body, secure_parser()))
    except etree.XMLSyntaxError as err:
        res.findings.append(Finding("XP001", str(err), line=err.lineno))
        for f in res.findings:
            f.file = path.name
        return res
    root = tree.getroot()
    q = etree.QName(root)
    if v.get("root") and q.localname != v["root"]:
        res.findings.append(Finding("XP017", f"root <{q.localname}>, expected <{v['root']}>", line=root.sourceline))
    if "root_namespace" in v and (q.namespace or "") != (v["root_namespace"] or ""):
        res.findings.append(Finding("XP017", f"root namespace {q.namespace!r}, expected {v['root_namespace']!r}",
                                    line=root.sourceline))
    res.findings += _limits(root, cfg)
    xsd = _cfg_path(cfg, v.get("xsd"))
    if xsd:
        res.findings += _xsd_findings(cfg, tree, xsd, _xsd_cache if _xsd_cache is not None else {})
    records = _records(tree, cfg)
    res.data["records"] = len(records)
    keys = seen_keys if (seen_keys is not None and v.get("unique_scope") == "run") else {}
    key_xpaths = list(v.get("unique_xpaths", [])) + [f["xpath"] for f in v.get("fields", []) if f.get("key")
                                                    and f["xpath"] not in v.get("unique_xpaths", [])]
    rules = cfg.get("rules", [])
    for i, rec in enumerate(records, 1):
        rid, has_id = _record_id(rec, cfg, i)
        if cfg.get("record_id_xpath") and not has_id:
            res.findings.append(Finding("XP019", f"{rid} has no id", line=rec.sourceline))
        for xp in v.get("required_xpaths", []):
            vals = _texts(rec, xp, ns)
            if not vals or not any(t.strip() for t, _ in vals):
                res.findings.append(Finding("XP012", f"{rid}: required '{xp}' missing or empty", line=rec.sourceline))
        for frule in v.get("fields", []):
            vals = _texts(rec, frule["xpath"], ns)
            if frule.get("required") and not vals and frule["xpath"] not in v.get("required_xpaths", []):
                res.findings.append(Finding("XP012", f"{rid}: required '{frule['xpath']}' missing", line=rec.sourceline))
            for value, line in vals:
                if value == "" and not frule.get("required"):
                    continue
                bad = check_value(value, frule)
                if bad:
                    res.findings.append(Finding(bad[0], bad[1], line=line,
                                                level=frule.get("level", "")))
        for xp in key_xpaths:
            for value, line in _texts(rec, xp, ns):
                k = (xp, value.strip())
                if k in keys:
                    res.findings.append(Finding("XP016", f"Duplicate key {xp}='{value.strip()}' (first seen {keys[k]})",
                                                line=line))
                else:
                    keys[k] = f"{path.name}:{line}"
        for rule in rules:
            try:
                ok = rec.xpath(f"boolean({rule['assert']})", namespaces=ns)
            except etree.XPathError as err:
                raise ValueError(f"rule {rule.get('name')}: bad XPath: {err}") from err
            if not ok:
                res.findings.append(Finding("XP020", f"Rule '{rule.get('name', rule['assert'])}' failed for {rid}",
                                            line=rec.sourceline, level=rule.get("level", "error")))
    cp = v.get("output_codepage")
    if cp:
        bad_chars = sorted({ch for ch in text if ord(ch) > 127 and not _encodable(ch, cp)})
        if bad_chars:
            res.findings.append(Finding("XP021", f"{len(bad_chars)} character(s) not in {cp}: "
                                                 + " ".join(f"U+{ord(c):04X}" for c in bad_chars[:10])))
    for f in res.findings:
        f.file = path.name
    return res


def _encodable(ch: str, cp: str) -> bool:
    try:
        ch.encode(cp)
        return True
    except UnicodeEncodeError:
        return False


def xml_files(paths: list[str | Path], pattern: str = "*.xml") -> list[Path]:
    out: list[Path] = []
    for p in map(Path, paths):
        if p.is_dir():
            # a folder scan never descends into a `raw` folder (real client data) unless you point at it
            out += sorted(x for x in p.rglob(pattern) if x.is_file()
                          and "raw" not in x.relative_to(p).parts[:-1])
        elif p.is_file():
            out.append(p)
        else:
            raise FileNotFoundError(f"{p} does not exist")
    return out


def validate_paths(paths, cfg: dict) -> list[FileResult]:
    seen: dict = {}
    cache: dict = {}
    return [validate_file(f, cfg, seen, cache) for f in xml_files(paths)]


# --------------------------------------------------------------------------- profile

def _infer(value: str) -> str:
    s = value.strip()
    if s == "":
        return "empty"
    if re.fullmatch(r"(true|false)", s, re.I):
        return "boolean"
    if re.fullmatch(r"[+-]?\d+", s):
        return "int"
    if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+)", s):
        return "decimal"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return "date"
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?.*", s):
        return "datetime"
    if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", s):
        return "date_us"
    return "string"


_TYPE_RANK = ["empty", "boolean", "int", "decimal", "date", "date_us", "datetime", "string"]


def _merge_type(a: str | None, b: str) -> str:
    if a is None or a == "empty":
        return b
    if b == "empty" or a == b:
        return a
    if {a, b} <= {"int", "decimal"}:
        return "decimal"
    return "string"


def _ppath(el: etree._Element) -> str:
    parts = []
    while el is not None and isinstance(el.tag, str):
        parts.append(etree.QName(el).localname)
        el = el.getparent()
    return "/" + "/".join(reversed(parts))


def profile(files: list[Path], samples: int = 0) -> dict:
    """Structural fingerprint: per path count, per-parent occurrences, type, max length, child order."""
    paths: dict[str, dict] = {}

    def entry(p: str) -> dict:
        return paths.setdefault(p, {"count": 0, "parents": 0, "min_occurs": None, "max_occurs": 0,
                                    "type": None, "max_length": 0, "children": [], "order_stable": True,
                                    "attributes": [], "samples": []})

    nfiles = 0
    for f in files:
        try:
            root = etree.parse(str(f), secure_parser()).getroot()
        except etree.XMLSyntaxError:
            continue
        nfiles += 1
        for el in root.iter():
            if not isinstance(el.tag, str):
                continue
            p = _ppath(el)
            e = entry(p)
            e["count"] += 1
            kids = [c for c in el if isinstance(c.tag, str)]
            inst = e.setdefault("_inst", [])
            counts: dict[str, int] = defaultdict(int)
            for c in kids:
                counts[etree.QName(c).localname] += 1
            inst.append(counts)
            if kids:
                names = []
                for c in kids:
                    n = etree.QName(c).localname
                    if not names or names[-1] != n:
                        names.append(n)
                known = e["children"]
                for n in names:
                    if n not in known:
                        known.append(n)
                pos = [known.index(n) for n in names]
                if pos != sorted(pos) or len(set(names)) != len(names):
                    e["order_stable"] = False
            else:
                val = el.text or ""
                e["type"] = _merge_type(e["type"], _infer(val))
                e["max_length"] = max(e["max_length"], len(val))
                if samples and len(e["samples"]) < samples and val.strip() and val not in e["samples"]:
                    e["samples"].append(val)
            for a, av in el.attrib.items():
                an = etree.QName(a).localname
                if an not in e["attributes"]:
                    e["attributes"].append(an)
                ae = entry(p + "/@" + an)
                ae["count"] += 1
                ae["type"] = _merge_type(ae["type"], _infer(av))
                ae["max_length"] = max(ae["max_length"], len(av))
    # per-parent occurrences over every instance of the parent, including empty ones
    for p, e in list(paths.items()):
        inst = e.pop("_inst", [])
        if e["children"]:
            for n in e["children"]:
                ce = entry(p + "/" + n)
                ks = [c.get(n, 0) for c in inst]
                ce["parents"] = len(ks)
                ce["min_occurs"] = min(ks) if ks else 0
                ce["max_occurs"] = max(ks) if ks else 0
    for p, e in paths.items():
        e.pop("_inst", None)
        if e["min_occurs"] is None:
            e["min_occurs"] = 1 if p.count("/") == 1 else 0
        if not samples:
            e.pop("samples")
    return {"schema": "docgenhandler.profile/1", "files": nfiles,
            "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "paths": paths}


def profile_diff(a: dict, b: dict, length_growth: float = 0.0) -> list[dict]:
    pa, pb = a["paths"], b["paths"]
    out = []
    for p in sorted(set(pa) - set(pb)):
        out.append({"path": p, "change": "dropped"})
    for p in sorted(set(pb) - set(pa)):
        out.append({"path": p, "change": "new"})
    for p in sorted(set(pa) & set(pb)):
        x, y = pa[p], pb[p]
        if x.get("type") and y.get("type") and x["type"] != y["type"] and "empty" not in (x["type"], y["type"]):
            out.append({"path": p, "change": "type", "from": x["type"], "to": y["type"]})
        if (x["min_occurs"], x["max_occurs"]) != (y["min_occurs"], y["max_occurs"]):
            out.append({"path": p, "change": "cardinality",
                        "from": f"{x['min_occurs']}..{x['max_occurs']}", "to": f"{y['min_occurs']}..{y['max_occurs']}"})
        if length_growth and x["max_length"] and y["max_length"] > x["max_length"] * (1 + length_growth):
            out.append({"path": p, "change": "length", "from": x["max_length"], "to": y["max_length"]})
    return out


def infer_xsd(prof: dict, typed: bool = False) -> str:
    """Permissive XSD from a profile. Elements seen in every parent are required; others optional."""
    paths = prof["paths"]
    xs_type = {"int": "xs:integer", "decimal": "xs:decimal", "date": "xs:date", "boolean": "xs:boolean"}

    def element(p: str, ind: str) -> list[str]:
        e = paths[p]
        name = p.rsplit("/", 1)[1]
        occurs = ""
        if p.count("/") > 1:
            lo = min(e["min_occurs"], 1)  # a sample count is not a contract minimum
            hi = "unbounded" if e["max_occurs"] > 1 else "1"
            occurs = (f' minOccurs="{lo}"' if lo != 1 else "") + (f' maxOccurs="{hi}"' if hi != "1" else "")
        kids = [c for c in e["children"] if f"{p}/{c}" in paths]
        attrs = [a for a in e["attributes"]]
        if not kids and not attrs:
            t = xs_type.get(e.get("type") or "", "xs:string") if typed else "xs:string"
            return [f'{ind}<xs:element name="{name}" type="{t}"{occurs}/>']
        lines = [f'{ind}<xs:element name="{name}"{occurs}>', f"{ind}  <xs:complexType" +
                 (' mixed="true"' if not kids else "") + ">"]
        if kids:
            if e["order_stable"]:
                lines.append(f"{ind}    <xs:sequence>")
                for c in kids:
                    lines += element(f"{p}/{c}", ind + "      ")
                lines.append(f"{ind}    </xs:sequence>")
            else:
                lines.append(f'{ind}    <xs:choice minOccurs="0" maxOccurs="unbounded">')
                for c in kids:
                    sub = element(f"{p}/{c}", ind + "      ")
                    sub[0] = re.sub(r' (minOccurs|maxOccurs)="[^"]*"', "", sub[0])
                    lines += sub
                lines.append(f"{ind}    </xs:choice>")
        for a in attrs:
            lines.append(f'{ind}    <xs:attribute name="{a}" type="xs:string"/>')
        lines += [f"{ind}  </xs:complexType>", f"{ind}</xs:element>"]
        return lines

    roots = [p for p in paths if p.count("/") == 1]
    body = [line for r in roots for line in element(r, "  ")]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<!-- Inferred by docgenhandler from {prof["files"]} sample file(s) on {prof["generated"]}.\n'
            '     Elements present under every parent are required, repeated ones unbounded.\n'
            '     Review before using it as a gate: it describes the samples, not the contract. -->\n'
            '<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" elementFormDefault="qualified">\n'
            + "\n".join(body) + "\n</xs:schema>\n")


# --------------------------------------------------------------------------- normalize / split / mask

def normalize_bytes(raw: bytes, strip_doctype: bool = False, fix_control_chars: bool = False,
                    eol: str = "lf", pretty: bool = False, c14n: bool = False,
                    source_encoding: str | None = None) -> tuple[bytes, list[str]]:
    changes: list[str] = []
    if raw.startswith(BOM):
        raw = raw[3:]
        changes.append("removed BOM")
    m = DECL.match(raw)
    enc = (m.group(1).decode("ascii") if m else None) or source_encoding or "utf-8"
    try:
        text = raw.decode(enc)
    except UnicodeDecodeError:
        text = raw.decode("cp1252", errors="replace")
        changes.append(f"bytes did not decode as {enc}; decoded as cp1252")
    if enc.lower().replace("_", "-") not in ("utf-8", "utf8"):
        changes.append(f"transcoded {enc} -> UTF-8")
    text, n = re.subn(r"^\s*<\?xml[^>]*\?>", '<?xml version="1.0" encoding="UTF-8"?>', text, count=1)
    if strip_doctype:
        text, k = DOCTYPE.subn("", text, count=1)
        if k:
            changes.append("removed DOCTYPE")
            text = re.sub(r"(\?>)\s*\n\s*\n", r"\1\n", text, count=1)
    if fix_control_chars:
        text, k = CTRL.subn("", text)
        if k:
            changes.append(f"removed {k} control character(s)")
    new = text.replace("\r\n", "\n").replace("\r", "\n")
    if new != text:
        changes.append("normalized line endings")
    text = new
    if pretty or c14n:
        root = etree.fromstring(text.encode("utf-8"), secure_parser(remove_blank_text=pretty))
        if c14n:
            data = etree.tostring(root, method="c14n")
            changes.append("canonicalized (C14N)")
        else:
            data = etree.tostring(root, pretty_print=True, xml_declaration=True, encoding="UTF-8")
            changes.append("pretty-printed")
        text = data.decode("utf-8")
    if eol == "crlf":
        text = text.replace("\n", "\r\n")
    return text.encode("utf-8"), changes


def split_file(path: Path, cfg: dict, out: Path) -> list[Path]:
    tree = etree.parse(str(path), secure_parser())
    records = _records(tree, cfg)
    if not records:
        raise ValueError(f"{path}: no records at {cfg.get('record_xpath')}")
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for i, rec in enumerate(records, 1):
        rid, _ = _record_id(rec, cfg, i)
        shell = deepcopy(tree.getroot())
        for r in shell.xpath(cfg["record_xpath"], namespaces=_ns(cfg)):
            r.getparent().remove(r)
        parent_path = tree.getpath(rec.getparent())
        target = shell if rec.getparent() is tree.getroot() else shell.xpath(
            parent_path.replace(tree.getpath(tree.getroot()), ".", 1))[0]
        target.append(deepcopy(rec))
        name = re.sub(r"[^A-Za-z0-9._-]+", "_", rid) or f"record{i}"
        dest = out / f"{path.stem}__{name}.xml"
        if dest.exists():
            dest = out / f"{path.stem}__{name}__{i}.xml"
        dest.write_bytes(etree.tostring(shell, xml_declaration=True, encoding="UTF-8", pretty_print=True))
        written.append(dest)
    return written


FIRST = ["Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Avery", "Quinn", "Parker", "Reese",
         "Rowan", "Sage", "Emerson", "Finley", "Hayden", "Kendall"]
LAST = ["Smith", "Johnson", "Brown", "Miller", "Davis", "Wilson", "Moore", "Clark", "Lewis", "Walker",
        "Hall", "Young", "King", "Wright", "Scott", "Green"]
STREETS = ["Main St", "Oak Ave", "Maple Dr", "Cedar Ln", "Park Blvd", "Lake Rd", "Hill St", "River Way"]


def _h(salt: str, kind: str, value: str) -> bytes:
    return hmac.new(salt.encode("utf-8"), f"{kind}\x00{value}".encode("utf-8"), hashlib.sha256).digest()


def mask_value(value: str, how: str, salt: str) -> str:
    """Deterministic pseudonym: the same input and salt give the same output in every file."""
    if not value.strip():
        return value
    h = _h(salt, how, value.strip())
    if how == "first":
        return FIRST[h[0] % len(FIRST)]
    if how == "last":
        return LAST[h[1] % len(LAST)]
    if how == "name":
        if "," in value:   # "Last, First"
            return f"{LAST[h[1] % len(LAST)]}, {FIRST[h[0] % len(FIRST)]}"
        return f"{FIRST[h[0] % len(FIRST)]} {LAST[h[1] % len(LAST)]}"
    if how == "digits":
        it = iter(h * 4)
        return "".join(str(next(it) % 10) if c.isdigit() else c for c in value)
    if how == "street":
        return f"{100 + int.from_bytes(h[:2], 'big') % 9800} {STREETS[h[2] % len(STREETS)]}"
    if how == "date":
        try:
            d = dt.date.fromisoformat(value.strip()[:10])
        except ValueError:
            return value
        return (d + dt.timedelta(days=(h[0] % 61) - 30)).isoformat() + value.strip()[10:]
    if how == "keep":
        return value
    return "H" + h.hex()[:10].upper()   # hash


def mask_tree(tree: etree._ElementTree, rules: list[dict], salt: str, ns: dict) -> int:
    n = 0
    for rule in rules:
        for node in tree.xpath(rule["xpath"], namespaces=ns):
            if isinstance(node, etree._Element):
                if len(node):
                    continue
                node.text = mask_value(node.text or "", rule.get("as", "hash"), salt)
                n += 1
            elif getattr(node, "is_attribute", False):
                node.getparent().set(node.attrname, mask_value(str(node), rule.get("as", "hash"), salt))
                n += 1
    return n


def mask_file(src: Path, dest: Path, cfg: dict, salt: str) -> int:
    if not salt or len(salt) < 8:
        raise ValueError("mask needs a secret salt of at least 8 characters (--salt or DGH_MASK_SALT)")
    raw = src.read_bytes()
    tree = etree.ElementTree(etree.fromstring(raw[3:] if raw.startswith(BOM) else raw, secure_parser()))
    n = mask_tree(tree, cfg.get("mask", []), salt, _ns(cfg))
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(etree.tostring(tree, xml_declaration=True, encoding="UTF-8"))
    return n


def transform_file(xslt: Path, src: Path, dest: Path, params: dict | None = None) -> list[str]:
    tr = etree.XSLT(etree.parse(str(xslt), secure_parser()))
    out = tr(etree.parse(str(src), secure_parser()),
             **{k: etree.XSLT.strparam(v) for k, v in (params or {}).items()})
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(bytes(out))
    return [str(e) for e in tr.error_log]


# --------------------------------------------------------------------------- semantic diff

def _diff_cfg(cfg: dict) -> dict:
    d = dict(cfg.get("diff", {}))
    d.setdefault("ignore_xpaths", [])
    d.setdefault("ignore_path_regex", [])
    d.setdefault("sort_children", {})
    d.setdefault("numeric_tolerance", 0)
    d.setdefault("value_rules", [])
    d.setdefault("compare_namespaces", False)
    return d


def _prepare(path: Path, cfg: dict) -> etree._Element:
    d = _diff_cfg(cfg)
    ns = _ns(cfg)
    raw = path.read_bytes()
    root = etree.fromstring(raw[3:] if raw.startswith(BOM) else raw, secure_parser(remove_blank_text=True,
                                                                                    remove_comments=True))
    tree = root.getroottree()
    for xp in d["ignore_xpaths"]:
        for node in tree.xpath(xp, namespaces=ns):
            if isinstance(node, etree._Element) and node.getparent() is not None:
                node.getparent().remove(node)
            elif getattr(node, "is_attribute", False):
                del node.getparent().attrib[node.attrname]
    for xp, key in d["sort_children"].items():
        for parent in tree.xpath(xp, namespaces=ns):
            kids = list(parent)
            kids.sort(key=lambda c: str(c.xpath(f"string({key})", namespaces=ns)))
            for c in kids:
                parent.append(c)
    return root


def _norm_value(value: str, d: dict) -> str:
    v = (value or "").strip()
    for rule in d["value_rules"]:
        v = re.sub(rule["pattern"], rule["replace"], v)
    return v


def _num(v: str) -> Decimal | None:
    try:
        return Decimal(v)
    except (InvalidOperation, ValueError):
        return None


def _leaf_paths(el: etree._Element, base: str) -> list[str]:
    kids = [c for c in el if isinstance(c.tag, str)]
    if not kids:
        return [base]
    out = []
    for c in kids:
        out += _leaf_paths(c, f"{base}/{etree.QName(c).localname}")
    return out


def semantic_diff(a: etree._Element, b: etree._Element, cfg: dict, limit: int = 500) -> list[dict]:
    d = _diff_cfg(cfg)
    tol = Decimal(str(d["numeric_tolerance"] or 0))
    ign = [re.compile(r) for r in d["ignore_path_regex"]]
    out: list[dict] = []

    def name(el):
        return el.tag if d["compare_namespaces"] else etree.QName(el).localname

    def add(path, kind, x=None, y=None):
        if len(out) < limit and not any(r.search(path) for r in ign):
            out.append({"path": path, "kind": kind, "baseline": x, "candidate": y})

    def walk(x, y, path):
        ax = {etree.QName(k).localname: _norm_value(v, d) for k, v in x.attrib.items()}
        ay = {etree.QName(k).localname: _norm_value(v, d) for k, v in y.attrib.items()}
        for k in sorted(set(ax) | set(ay)):
            if ax.get(k) != ay.get(k):
                add(f"{path}/@{k}", "attribute", ax.get(k), ay.get(k))
        kx = [c for c in x if isinstance(c.tag, str)]
        ky = [c for c in y if isinstance(c.tag, str)]
        if not kx and not ky:
            vx, vy = _norm_value(x.text, d), _norm_value(y.text, d)
            if vx != vy:
                nx, ny = _num(vx), _num(vy)
                if nx is not None and ny is not None and abs(nx - ny) <= tol:
                    return
                add(path, "value", vx, vy)
            return
        groups_x: dict[str, list] = defaultdict(list)
        groups_y: dict[str, list] = defaultdict(list)
        order: list[str] = []
        for c in kx:
            groups_x[name(c)].append(c)
            order.append(name(c)) if name(c) not in order else None
        for c in ky:
            groups_y[name(c)].append(c)
            order.append(name(c)) if name(c) not in order else None
        for n in order:
            gx, gy = groups_x.get(n, []), groups_y.get(n, [])
            local = etree.QName(n).localname
            multi = max(len(gx), len(gy)) > 1
            for i in range(max(len(gx), len(gy))):
                p = f"{path}/{local}" + (f"[{i + 1}]" if multi else "")
                if i >= len(gy):
                    for lp in _leaf_paths(gx[i], p):
                        add(lp, "missing", "present", None)
                elif i >= len(gx):
                    for lp in _leaf_paths(gy[i], p):
                        add(lp, "extra", None, "present")
                else:
                    walk(gx[i], gy[i], p)

    if name(a) != name(b):
        add("/", "root", name(a), name(b))
        return out
    walk(a, b, "/" + etree.QName(a).localname)
    return out


def diff_files(a: Path, b: Path, cfg: dict) -> list[dict]:
    return semantic_diff(_prepare(Path(a), cfg), _prepare(Path(b), cfg), cfg)


# --------------------------------------------------------------------------- verify

def _pair_name(rel: str, cfg: dict) -> str:
    name = rel
    for r in cfg.get("pairing", {}).get("rename", []):
        name = re.sub(r["pattern"], r["replace"], name)
    return name


def _listing(root: Path, cfg: dict) -> dict[str, Path]:
    excl = [re.compile(x) for x in cfg.get("pairing", {}).get("exclude", [])]
    out = {}
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if any(x.search(rel) for x in excl):
            continue
        key = _pair_name(rel, cfg)
        if key in out:
            raise ValueError(f"{root}: '{rel}' and '{out[key].relative_to(root)}' pair to the same name '{key}'")
        out[key] = p
    return out


def _text_lines(p: Path, cfg: dict) -> list[str]:
    rx = [re.compile(r) for r in cfg.get("text", {}).get("ignore_regex", [])]
    lines = p.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").split("\n")
    return [ln for ln in lines if not any(r.search(ln) for r in rx)]


def pdf_info(p: Path) -> dict | None:
    """pages, sizes, fonts, per-page text using pypdf, else Poppler, else None."""
    try:
        import pypdf  # type: ignore
        r = pypdf.PdfReader(str(p))
        fonts, texts, sizes = set(), [], []
        for page in r.pages:
            texts.append(page.extract_text() or "")
            sizes.append((round(float(page.mediabox.width)), round(float(page.mediabox.height))))
            res = page.get("/Resources") or {}
            for f in (res.get("/Font") or {}).values():
                base = f.get_object().get("/BaseFont")
                if base:
                    fonts.add(str(base).lstrip("/").split("+")[-1])
        return {"pages": len(r.pages), "sizes": sizes, "fonts": sorted(fonts), "text": texts}
    except ImportError:
        pass
    if shutil.which("pdfinfo") and shutil.which("pdftotext"):
        info = subprocess.run(["pdfinfo", str(p)], capture_output=True, text=True, timeout=60).stdout
        m = re.search(r"^Pages:\s+(\d+)", info, re.M)
        pages = int(m.group(1)) if m else 0
        sz = re.search(r"^Page size:\s+([\d.]+) x ([\d.]+)", info, re.M)
        size = (round(float(sz.group(1))), round(float(sz.group(2)))) if sz else (0, 0)
        txt = subprocess.run(["pdftotext", "-layout", str(p), "-"], capture_output=True, text=True,
                             timeout=120).stdout.split("\f")[:pages]
        fonts: list[str] = []
        if shutil.which("pdffonts"):
            lines = subprocess.run(["pdffonts", str(p)], capture_output=True, text=True, timeout=60).stdout.splitlines()[2:]
            fonts = sorted({ln.split()[0].split("+")[-1] for ln in lines if ln.strip()})
        return {"pages": pages, "sizes": [size] * pages, "fonts": fonts, "text": txt}
    return None


def compare_pair(a: Path, b: Path, rel: str, cfg: dict) -> list[Finding]:
    ext = a.suffix.lower()
    out: list[Finding] = []
    if ext == ".xml":
        try:
            for d in diff_files(a, b, cfg):
                out.append(Finding("VF003", f"{d['path']}: {d['kind']} {d['baseline']!r} -> {d['candidate']!r}", rel))
        except etree.XMLSyntaxError as err:
            out.append(Finding("XP001", f"cannot compare: {err}", rel))
    elif ext in (".txt", ".log", ".csv", ".dat"):
        la, lb = _text_lines(a, cfg), _text_lines(b, cfg)
        if la != lb:
            import difflib
            delta = [x for x in difflib.unified_diff(la, lb, lineterm="", n=0) if x[:1] in "+-" and x[:3] not in ("+++", "---")]
            out.append(Finding("VF004", "; ".join(delta[:6]), rel))
    elif ext == ".ps":
        return _compare_ps(a, b, rel, cfg)
    elif ext == ".pdf":
        ia, ib = pdf_info(a), pdf_info(b)
        if ia is None or ib is None:
            if _sha(a) != _sha(b):
                out.append(Finding("VF010", "bytes differ; install pypdf or Poppler for a page-level comparison", rel))
            return out
        if ia["pages"] != ib["pages"]:
            out.append(Finding("VF006", f"pages {ia['pages']} -> {ib['pages']}", rel))
        if ia["sizes"][:1] != ib["sizes"][:1]:
            out.append(Finding("VF009", f"page size {ia['sizes'][:1]} -> {ib['sizes'][:1]}", rel))
        if ia["fonts"] != ib["fonts"] and not cfg.get("pdf", {}).get("ignore_fonts"):
            added = sorted(set(ib["fonts"]) - set(ia["fonts"]))
            removed = sorted(set(ia["fonts"]) - set(ib["fonts"]))
            out.append(Finding("VF007", f"fonts added {added} removed {removed}", rel))
        rx = [re.compile(r) for r in cfg.get("pdf", {}).get("ignore_text_regex", [])]

        def clean(t):
            for r in rx:
                t = r.sub("", t)
            return " ".join(t.split())
        for i in range(min(ia["pages"], ib["pages"])):
            if clean(ia["text"][i]) != clean(ib["text"][i]):
                out.append(Finding("VF008", f"page {i + 1} text differs", rel))
        regions = cfg.get("pdf", {}).get("regions") or []
        if regions:
            from . import printcheck
            out += [Finding(code, msg, rel) for code, msg in printcheck.region_problems(a, b, regions)]
    else:
        if _sha(a) != _sha(b):
            out.append(Finding("VF005", "SHA-256 differs", rel, level=cfg.get("binary_mismatch_level", "warning")))
    return out


def _compare_ps(a: Path, b: Path, rel: str, cfg: dict) -> list[Finding]:
    """PostScript pair: DSC facts first, then convert both with Ghostscript and compare as PDF."""
    import tempfile
    from . import printcheck
    out: list[Finding] = []
    fa, fb = printcheck.ps_facts(a), printcheck.ps_facts(b)
    if not fb["dsc"]:
        out.append(Finding("VF011", f"candidate has no %!PS-Adobe header (starts {fb['header']!r})", rel))
    if fb["pages"] is None:
        out.append(Finding("VF011", "candidate has no %%Pages count", rel))
    if fa["pages"] is not None and fb["pages"] is not None and fa["pages"] != fb["pages"]:
        out.append(Finding("VF006", f"%%Pages {fa['pages']} -> {fb['pages']}", rel))
    if fa["fonts"] != fb["fonts"]:
        added = sorted(set(fb["fonts"]) - set(fa["fonts"]))
        removed = sorted(set(fa["fonts"]) - set(fb["fonts"]))
        out.append(Finding("VF011", f"needed fonts added {added} removed {removed}", rel))
    if fa["setpagedevice"] != fb["setpagedevice"]:
        out.append(Finding("VF011", f"setpagedevice calls (trays, duplex) {fa['setpagedevice']} -> "
                                    f"{fb['setpagedevice']}", rel, level="warning"))
    gs = printcheck.find_gs(cfg)
    if not gs or cfg.get("ps", {}).get("convert") is False:
        if _sha(a) != _sha(b):
            out.append(Finding("VF012", "bytes differ; PostScript not converted", rel))
        return out
    with tempfile.TemporaryDirectory(prefix="dgh-ps-") as tmp:
        try:
            pa = printcheck.ps_to_pdf(a, Path(tmp) / "baseline.pdf", gs)
            pb = printcheck.ps_to_pdf(b, Path(tmp) / "candidate.pdf", gs)
        except (RuntimeError, OSError, subprocess.TimeoutExpired) as err:
            out.append(Finding("VF012", str(err), rel))
            return out
        pdf_findings = compare_pair(pa, pb, rel, cfg)
    # %%Pages already reported a page-count change; keep one VF006 per file
    if any(f.code == "VF006" for f in out):
        pdf_findings = [f for f in pdf_findings if f.code != "VF006"]
    return out + pdf_findings


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_dirs(base: Path, cand: Path, cfg: dict) -> list[FileResult]:
    la, lb = _listing(base, cfg), _listing(cand, cfg)
    results = []
    for key in sorted(set(la) | set(lb)):
        r = FileResult(key)
        if key not in lb:
            r.findings.append(Finding("VF001", "no matching candidate output", key))
        elif key not in la:
            r.findings.append(Finding("VF002", "no matching baseline output", key))
        else:
            r.findings += compare_pair(la[key], lb[key], key, cfg)
            r.data = {"baseline": str(la[key]), "candidate": str(lb[key])}
        results.append(r)
    return results


# --------------------------------------------------------------------------- manifest

def manifest_create(root: Path) -> dict:
    files = {p.relative_to(root).as_posix(): {"sha256": _sha(p), "bytes": p.stat().st_size}
             for p in sorted(root.rglob("*")) if p.is_file()}
    return {"schema": "docgenhandler.manifest/1", "root": root.name,
            "created": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "files": files}


def manifest_check(root: Path, manifest: dict) -> list[Finding]:
    out = []
    have = {p.relative_to(root).as_posix(): p for p in root.rglob("*") if p.is_file()}
    for rel, meta in manifest["files"].items():
        if rel not in have:
            out.append(Finding("MF002", "missing", rel))
        elif _sha(have[rel]) != meta["sha256"]:
            out.append(Finding("MF001", "changed", rel))
    for rel in sorted(set(have) - set(manifest["files"])):
        out.append(Finding("MF003", "not in manifest", rel))
    return out


# --------------------------------------------------------------------------- reports

def summarize(results: list[FileResult]) -> dict:
    f = [x for r in results for x in r.findings]
    return {"items": len(results), "passed": sum(1 for r in results if r.ok),
            "failed": sum(1 for r in results if not r.ok),
            "errors": sum(1 for x in f if x.level == "error"),
            "warnings": sum(1 for x in f if x.level == "warning"),
            "by_code": dict(sorted({c: sum(1 for x in f if x.code == c) for c in {x.code for x in f}}.items()))}


def write_reports(results: list[FileResult], out: Path, title: str, stem: str = "report") -> dict:
    out.mkdir(parents=True, exist_ok=True)
    s = summarize(results)
    rep = {"schema": "docgenhandler.preflight/1", "title": title,
           "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "summary": s, "items": [r.as_dict() for r in results]}
    (out / f"{stem}.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    (out / f"{stem}.junit.xml").write_bytes(_junit(results, title))
    (out / f"{stem}.html").write_text(_html(rep), encoding="utf-8")
    return rep


def _junit(results: list[FileResult], title: str) -> bytes:
    suite = etree.Element("testsuite", name=title, tests=str(len(results)),
                          failures=str(sum(1 for r in results if not r.ok)))
    for r in results:
        tc = etree.SubElement(suite, "testcase", classname=title, name=r.path)
        if not r.ok:
            fl = etree.SubElement(tc, "failure", message=f"{len(r.errors)} error(s)")
            fl.text = "\n".join(str(f) for f in r.findings)
    return etree.tostring(suite, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def _html(rep: dict) -> str:
    s = rep["summary"]
    e = html.escape
    rows = []
    for it in rep["items"]:
        cls = "pass" if it["ok"] else "fail"
        nerr = sum(1 for f in it["findings"] if f["level"] == "error")
        nw = sum(1 for f in it["findings"] if f["level"] == "warning")
        body = "".join(f"<tr class='{f['level']}'><td>{f['level']}</td><td>{f['code']}</td>"
                       f"<td>{e(str(f['file']))}{':' + str(f['line']) if f['line'] else ''}</td><td>{e(f['message'])}</td></tr>"
                       for f in it["findings"])
        rows.append(f"<details{' open' if not it['ok'] else ''}><summary class='{cls}'><b>{cls.upper()}</b> "
                    f"{e(it['path'])} <span class='muted'>{nerr} errors · {nw} warnings</span></summary>"
                    f"<table>{body}</table></details>")
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>{e(rep['title'])}</title>
<style>body{{font:14px/1.45 system-ui,sans-serif;margin:2rem;max-width:1200px;color:#1d1d1f}}
.kpi{{display:flex;gap:1rem;margin:1rem 0 2rem}}.kpi div{{border:1px solid #ddd;border-radius:8px;padding:.6rem 1rem}}
.kpi b{{display:block;font-size:1.4rem}}details{{border:1px solid #e3e3e3;border-radius:6px;margin:.4rem 0;padding:.4rem .8rem}}
summary.pass b{{color:#1a7f37}}summary.fail b{{color:#c62828}}table{{border-collapse:collapse;width:100%;font-size:13px}}
td{{border-top:1px solid #eee;padding:3px 6px;vertical-align:top}}tr.error td:first-child{{color:#c62828}}
tr.warning td:first-child{{color:#b26a00}}.muted{{color:#777}}</style></head><body>
<h1>{e(rep['title'])}</h1><p class="muted">Generated {rep['generated']}</p>
<div class="kpi"><div><b>{s['items']}</b>items</div><div><b style="color:#1a7f37">{s['passed']}</b>passed</div>
<div><b style="color:#c62828">{s['failed']}</b>failed</div><div><b>{s['errors']}</b>errors</div>
<div><b>{s['warnings']}</b>warnings</div></div>{''.join(rows)}</body></html>"""


def regress(inputs: list[Path], base: Path | None, cand: Path | None, cfg: dict, out: Path) -> dict:
    results = validate_paths(inputs, cfg) if inputs else []
    if base and cand:
        results += verify_dirs(base, cand, cfg)
    return write_reports(results, out, "xPression 4.6 to 23.4 regression", stem="regress")


def explain(code: str) -> str:
    c = code.upper()
    if c not in CODES:
        raise ValueError(f"unknown code {code}; known: {', '.join(sorted(CODES))}")
    level, text = CODES[c]
    return f"{c} ({level}): {text}"
