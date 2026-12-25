#!/usr/bin/env python3
# @name: xml-triage
# @description: find why an input XML that ran in 4.6 fails in 23.4, match it to the job log, and write a repaired copy
# @usage: xml-triage scan FILES [--log LOGS] [--limits limits.csv] | limits --log LOGS | extract FILE --record N --out DIR | repair FILE --out DIR [--plan plan.csv]
# @when: a batch or preview fails on an XML file and you need to know if the file, the data source definition or the server is at fault
# @tags: data, batch, triage, migration
# @platform: any
"""Triage and repair input XML that worked in xPression 4.6 and fails in 23.4.

Never changes a source file, never sends anything, and never prints a field value: only element names,
line numbers, lengths and masked shapes (9 = digit, A = letter). `extract` and `repair` write real data
to the folder you name, so keep that folder on the machine the file came from.

Exit codes: 0 clean, 1 findings, 2 usage or input error.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import glob
import hashlib
import html
import re
import sys
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

from lxml import etree

BOM = b"\xef\xbb\xbf"
DECL = re.compile(rb"^\s*<\?xml[^>]*?encoding=[\"']([\w.-]+)[\"']")
CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
CTRL_REF = re.compile(r"&#(?:x0*(?:[0-8bBcCeEfF]|1[0-9a-fA-F])|0*(?:[0-8]|1[124-9]|2\d|3[01]));")
BARE_AMP = re.compile(r"&(?!#\d+;|#x[0-9a-fA-F]+;|[A-Za-z_][\w.-]*;)")
NAMED = re.compile(r"&(?!(?:amp|lt|gt|quot|apos);)([A-Za-z][A-Za-z0-9]*);")
PROTECT = re.compile(r"<!\[CDATA\[.*?\]\]>|<!--.*?-->", re.S)

# Log lines. TRUNC is HSQLDB 2.x wording (CORE-731); MSSQL is SQL Server wording.
TRUNC = re.compile(r"string data, right truncation\s*;?\s*(?:size limit:\s*(\d+))?\s*table:\s*\"?([\w$]+)\"?\s*column:\s*\"?([\w$]+)", re.I)
CAST = re.compile(r"data exception: (invalid character value for cast|invalid datetime format|numeric value out of range)", re.I)
MSSQL = re.compile(r"string or binary data would be truncated(?: in table '([^']+)', column '([^']+)')?", re.I)
FMT = re.compile(r"formatting variable\s*\[(\w+)\.(\w+)\](?:.*?format\s*\[([^\]]*)\])?", re.I)
CLASS = re.compile(r"(?:NoClassDefFoundError|ClassNotFoundException):?\s+([\w.$/]+)")
TEMPLATE = [
    ("a text piece loaded with no HTML body", re.compile(r"because \"html\" is null", re.I)),
    ("no category found for the document (BDT)", re.compile(r"Unable to retrieve the category for the BDT", re.I)),
]
PARSE = re.compile(r"SAXParseException|XMLStreamException|JDOMParseException|MalformedByteSequenceException", re.I)

WHO = {
    "file": "FILE: run `repair` for a test copy, and get the feed fixed at the sender",
    "sender": "FILE: `repair` will not fix this; get a corrected file from the sender",
    "definition": "DEFINITION: widen the field in the 23.4 data source definition; the file is valid",
    "format": "MAPPING OR FORMAT: compare the value shape with the variable format",
    "template": "TEMPLATE: probably content or configuration, not the XML; check this template in the 23.4 repository",
    "server": "SERVER: the XML is not the cause, so changing it will not help",
}


def fail(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(2)


def expand(items: list[str], suffixes: tuple[str, ...]) -> list[Path]:
    out: list[Path] = []
    for item in items:
        hits = [Path(item)] if Path(item).exists() else [Path(p) for p in sorted(glob.glob(item))]
        if not hits:
            fail(f"nothing matches {item}")
        for p in hits:
            out += sorted(x for x in p.rglob("*") if x.is_file() and x.suffix.lower() in suffixes) if p.is_dir() else [p]
    return list(dict.fromkeys(out))


def shape(v: str) -> str:
    s = re.sub(r"[^\W\d_]", "A", re.sub(r"\d", "9", v.strip()))
    return s if len(s) <= 24 else s[:20] + f"...({len(v)})"


def norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def group_of(table: str) -> str:
    return re.sub(r"_\d{6,}$", "", table)        # CALCULATED_1796143898576 -> CALCULATED


# ------------------------------------------------------------------ logs

def read_logs(paths: list[Path]) -> dict:
    r = {"limits": {}, "trunc": Counter(), "format": Counter(), "formats": {}, "class": Counter(), "cast": Counter(),
         "mssql": Counter(), "template": Counter(), "parse": 0, "files": len(paths)}
    for p in paths:
        with open(p, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if m := TRUNC.search(line):
                    key = (group_of(m[2]).upper(), m[3].upper())
                    r["trunc"][key] += 1
                    if m[1]:
                        r["limits"][key] = int(m[1])
                elif m := CAST.search(line):
                    r["cast"][m[1].lower()] += 1
                elif m := MSSQL.search(line):
                    r["mssql"][(m[1] or "?", m[2] or "?")] += 1
                elif m := FMT.search(line):
                    key = (m[1].upper(), m[2].upper())
                    r["format"][key] += 1
                    if m[3]:
                        r["formats"][key] = m[3]
                elif m := CLASS.search(line):
                    r["class"][m[1].replace("/", ".")] += 1
                elif hit := next((t for t, rx in TEMPLATE if rx.search(line)), None):
                    r["template"][hit] += 1
                elif PARSE.search(line):
                    r["parse"] += 1
    return r


def load_limits(path: str | None) -> dict:
    out: dict = {}
    if path:
        with open(path, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                try:
                    out[(row["group"].strip().upper(), row["column"].strip().upper())] = int(row["limit"])
                except (KeyError, ValueError, AttributeError):
                    fail(f"{path}: needs the columns group,column,limit with a whole number in limit")
    return out


# ------------------------------------------------------------------ files

def decode(raw: bytes) -> tuple[str, str, list[tuple]]:
    """(text, encoding used, problems). A problem is (code, line, text)."""
    probs: list[tuple] = []
    body = raw
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace"), "utf-16", probs
    if raw.startswith(BOM):
        probs.append(("BOM", 1, "UTF-8 byte order mark at the start (usually harmless; note it if nothing else is found)"))
        body = raw[3:]
    m = DECL.match(body)
    enc = m[1].decode() if m else "utf-8"
    try:
        return body.decode(enc), enc, probs
    except LookupError:
        probs.append(("ENCODING", 1, f"unknown declared encoding {enc}"))
        return body.decode("cp1252", errors="replace"), "cp1252", probs
    except UnicodeDecodeError as e:
        line = body.count(b"\n", 0, e.start) + 1
        probs.append(("ENCODING", line, f"declared {enc}, but byte 0x{body[e.start]:02X} is not valid {enc}; the file looks like Windows-1252"))
        return body.decode("cp1252", errors="replace"), "cp1252", probs


def outside(text: str, fn) -> str:
    """Apply fn to the text that is not inside CDATA or a comment."""
    out, pos = [], 0
    for m in PROTECT.finditer(text):
        out += [fn(text[pos:m.start()]), m[0]]
        pos = m.end()
    return "".join(out) + fn(text[pos:])


def text_problems(text: str) -> list[tuple]:
    probs = []
    blank = PROTECT.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), text)

    def add(code, rx, src, label):
        hits = [m for m in rx.finditer(src)]
        if hits:
            probs.append((code, src.count("\n", 0, hits[0].start()) + 1, f"{len(hits)} x {label}"))
    add("CONTROL_CHAR", CTRL, text, "control character, not allowed in XML 1.0")
    add("CONTROL_CHAR", CTRL_REF, blank, "numeric reference to a control character")
    add("BARE_AMPERSAND", BARE_AMP, blank, "& that is not written as &amp;")
    if "<!ENTITY" not in text:
        add("HTML_ENTITY", NAMED, blank, "named entity XML does not define, such as &nbsp;")
    if "<!DOCTYPE" in blank:
        probs.append(("DOCTYPE", blank[:blank.index("<!DOCTYPE")].count("\n") + 1,
                      "DOCTYPE present; a hardened parser can refuse it"))
    return probs


def parse(text: str):
    body = re.sub(r"^\s*<\?xml[^>]*\?>", "", text, count=1)
    pad = text[:len(text) - len(body)].count("\n")
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=True)
    return etree.fromstring(("\n" * pad + body).encode("utf-8"), parser)


def leafs(node):
    """(group, name, value, line) for every filled leaf element and attribute under node."""
    for e in node.iter():
        if not isinstance(e.tag, str):
            continue
        name = etree.QName(e).localname
        up = e.getparent()
        parent = etree.QName(up).localname if up is not None else ""
        if not len(e) and (e.text or "").strip():
            yield parent, name, e.text, e.sourceline
        for a, v in e.attrib.items():
            if v.strip():
                yield name, etree.QName(a).localname, v, e.sourceline


def records(root) -> list:
    """The repeating children of the root; if there are none, the whole document is one record."""
    kids = [c for c in root if isinstance(c.tag, str)]
    if not kids:
        return [root]
    tag, n = Counter(c.tag for c in kids).most_common(1)[0]
    if n > 1 or len(kids) == 1:
        return [c for c in kids if c.tag == tag]
    return [root]


def look(table: dict, group: str, name: str):
    """Match on group and column. None when the column exists only under another group."""
    g, c = norm(group), norm(name)
    return next((k for k in table if norm(k[0]) == g and norm(k[1]) == c), None)


def scan_file(p: Path, limits: dict, log: dict, where: dict) -> tuple[list[dict], int]:
    rows: list[dict] = []

    def add(who, code, rec, line, element, detail):
        rows.append({"file": p.name, "record": rec, "line": line or "", "code": code, "element": element,
                     "detail": detail, "owner": WHO[who]})
    text, _, probs = decode(p.read_bytes())
    for code, line, msg in probs + text_problems(text):
        add("file", code, "", line, "", msg)
    try:
        root = parse(text)
    except etree.XMLSyntaxError as e:
        msg = re.sub(r"\s*\(<string>.*", "", str(e))
        cut = text.lstrip().startswith("<") and (not re.search(r">\s*$", text) or "Premature end" in msg)
        try:
            parse(fix_text(p.read_bytes())[0])
            who = "file"
        except etree.XMLSyntaxError:
            who = "sender"
        add(who, "CUT_OFF" if cut else "NOT_WELL_FORMED", "", e.lineno, "", "the file ends early" if cut else msg)
        return rows, 0
    recs = records(root)
    for i, rec in enumerate(recs, 1):
        for group, name, value, line in leafs(rec):
            where[norm(name)].add(group)
            k = look(limits, group, name)
            # HSQLDB ignores trailing spaces when it checks the length (tested on 2.7.3)
            if k and len(value.rstrip(" ")) > limits[k]:
                add("definition", "TOO_LONG", i, line, f"{group}/{name}",
                    f"{len(value.rstrip(' '))} characters, limit {limits[k]}")
            k = look(log["format"], group, name)
            if k:
                plain = re.fullmatch(r"\s*-?\d+(\.\d+)?\s*", value)
                add("format", "FORMAT_SHAPE", i, line, f"{group}/{name}",
                    f"shape {shape(value)}, format [{log['formats'].get(k, '?')}]"
                    + ("; the value is a plain number, so look at the variable type and format" if plain
                       else "; the value is not a plain number"))
    return rows, len(recs)


def write_csv(path: Path, rows: list[dict], cols: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, cols)
        w.writeheader()
        w.writerows(rows)


def print_log(log: dict) -> None:
    print(f"Job log ({log['files']} file(s))")
    for c, n in log["class"].most_common():
        print(f"  {n:>5} x  missing Java class {c}\n           {WHO['server']}")
    for t, n in log["template"].most_common():
        print(f"  {n:>5} x  {t}\n           {WHO['template']}")
    for (g, c), n in log["trunc"].most_common():
        print(f"  {n:>5} x  value too long for {g}.{c}, limit {log['limits'].get((g, c), 'not stated')}")
    for (t, c), n in log["mssql"].most_common():
        print(f"  {n:>5} x  SQL Server truncation, table {t} column {c}")
    for (g, c), n in log["format"].most_common():
        print(f"  {n:>5} x  value does not fit format of {g}.{c} [{log['formats'].get((g, c), '?')}]")
    for m, n in log["cast"].most_common():
        print(f"  {n:>5} x  typed column refused a value: {m}")
    if log["parse"]:
        print(f"  {log['parse']:>5} x  XML parser error")
    if not any(log[k] for k in ("class", "template", "trunc", "mssql", "format", "cast", "parse")):
        print("  no failure pattern this tool knows; read the first ERROR or FATAL line")


def cmd_scan(a) -> int:
    files = expand(a.files, (".xml",))
    log = read_logs(expand(a.log, (".log", ".txt", ".out")) if a.log else [])
    limits = {**load_limits(a.limits), **log["limits"]}
    if a.log:
        print_log(log)
        print()
    rows: list[dict] = []
    seen: set = set()
    where: dict = defaultdict(set)
    for p in files:
        got, n = scan_file(p, limits, log, where)
        rows += got
        print(f"{p.name}: {n} record(s), {len(got)} finding(s)" if n else f"{p.name}: cannot be parsed")
        by: dict = defaultdict(list)
        for r in got:
            by[(r["code"], r["element"], r["owner"])].append(r)
        for (code, el, owner), rs in by.items():
            seen.add(norm(el.replace("/", "")))
            recs = sorted({r["record"] for r in rs if r["record"]})
            at = f"record {', '.join(map(str, recs[:8]))}{' ...' if len(recs) > 8 else ''}, " if recs else ""
            print(f"  {code:<16} {el or '-'}  x{len(rs)}  ({at}first at line {rs[0]['line'] or '?'})\n"
                  f"                   {rs[0]['detail']}\n                   {owner}")
    for g, c in [k for k in [*log["trunc"], *log["format"]] if norm(k[0] + k[1]) not in seen]:
        others = sorted(x for x in where.get(norm(c), ()) if norm(x) != norm(g))
        print(f"\nThe log names {g}.{c}, but no scanned file has a matching value there. "
              + (f"The files carry {c} under {', '.join(others)}: check the data source mapping."
                 if others else "Check that the log and the file are from the same run."))
    if not limits:
        print("\nNo field limits were given, so lengths were NOT checked. Add --log with the failed job's log, or --limits.")
    if a.out:
        write_csv(Path(a.out), rows, ["file", "record", "line", "code", "element", "detail", "owner"])
        print(f"\nwrote {a.out}")
    server = bool(log["class"])
    if server:
        print("\nVerdict: the log shows a missing Java class. Fix the server first; the file findings above are secondary.")
    return 1 if rows or server or log["template"] or log["trunc"] or log["format"] or log["cast"] or log["parse"] or log["mssql"] else 0


def cmd_limits(a) -> int:
    log = read_logs(expand(a.log, (".log", ".txt", ".out")))
    rows = [{"group": g, "column": c, "limit": n, "seen": log["trunc"][(g, c)]} for (g, c), n in sorted(log["limits"].items())]
    write_csv(Path(a.out), rows, ["group", "column", "limit", "seen"])
    print(f"wrote {len(rows)} limit(s) to {a.out}. A log only names fields that have already failed; "
          "add the rest from the data source definition.")
    return 0


# ------------------------------------------------------------------ extract and repair

def new_dir(out: str, src: Path) -> Path:
    d = Path(out).resolve()
    s = src.resolve().parent
    if d == s or s in d.parents:
        fail("--out must be outside the source file's folder, so that a watched folder never picks up a test copy")
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_new(p: Path, data: bytes) -> None:
    if p.exists():
        fail(f"{p} already exists; use a new folder")
    p.write_bytes(data)


def cmd_extract(a) -> int:
    src = Path(a.file)
    text, _, _ = decode(src.read_bytes())
    try:
        root = parse(text)
    except etree.XMLSyntaxError as e:
        fail(f"{src.name} cannot be parsed (line {e.lineno}); repair it first")
    recs = records(root)
    if not 1 <= a.record <= len(recs):
        fail(f"{src.name} has {len(recs)} record(s)")
    keep = recs[a.record - 1]
    for r in recs:
        if r is not keep:
            r.getparent().remove(r)
    out = new_dir(a.out, src) / f"{src.stem}.record{a.record}.xml"
    write_new(out, etree.tostring(root, xml_declaration=True, encoding="UTF-8"))
    print(f"wrote {out} (record {a.record} of {len(recs)}; contains real data)")
    return 0


def fix_text(raw: bytes) -> tuple[str, list[str], str]:
    text, enc, probs = decode(raw)
    done = [f"{c}: {m}" for c, _, m in probs]
    recode = any(c == "ENCODING" for c, _, _ in probs)
    if CTRL.search(text) or CTRL_REF.search(text):
        text, n = CTRL.subn("", text)
        count = [n]

        def drop(s):
            s, k = CTRL_REF.subn("", s)
            count[0] += k
            return s
        text = outside(text, drop)
        done.append(f"CONTROL_CHAR: removed {count[0]}")
    n_amp = [0, 0]

    def amps(s):
        s, k = BARE_AMP.subn("&amp;", s)
        n_amp[0] += k

        def ent(m):
            ch = html.unescape(m[0])
            if ch == m[0]:
                return m[0]
            n_amp[1] += 1
            return "".join(f"&#{ord(c)};" for c in ch)
        return NAMED.sub(ent, s) if "<!ENTITY" not in text else s
    text = outside(text, amps)
    if n_amp[0]:
        done.append(f"BARE_AMPERSAND: escaped {n_amp[0]}")
    if n_amp[1]:
        done.append(f"HTML_ENTITY: replaced {n_amp[1]}")
    if recode or enc.lower() == "utf-16":
        text = re.sub(r"(<\?xml[^>]*?encoding=[\"'])[\w.-]+", r"\g<1>UTF-8", text, count=1)
        enc = "utf-8"
    return text, done, enc


def change(value: str, action: str, arg: str) -> str:
    v = value.strip()
    if action == "trim":
        return value if len(value.rstrip(" ")) <= int(arg) else value[:int(arg)]
    if action == "amount":                       # $1,234.50 -> 1234.50, (12.00) -> -12.00
        s = re.sub(r"[$,\s]", "", v)
        s = "-" + s[1:-1] if re.fullmatch(r"\(.+\)", s) else s
        try:
            Decimal(s)
        except InvalidOperation:
            return value                        # not a number: leave it for a person
        return s
    if action == "date":                         # %m/%d/%Y>%Y-%m-%d
        a, b = arg.split(">")
        try:
            return dt.datetime.strptime(v, a).strftime(b)
        except ValueError:
            return value
    fail(f"unknown action {action!r}; use trim, amount or date")
    return value


def apply_plan(text: str, plan: list[dict]) -> tuple[str, list[str]]:
    """Edit only the named leaf values in place, so every other byte stays as it was."""
    done = []
    for row in plan:
        group, col = row["group"].strip(), row["column"].strip()
        blank = PROTECT.sub(lambda m: re.sub(r"[^\n]", " ", m[0]), text)
        hits = [m for m in re.finditer(r"<((?:[\w.-]+:)?([\w.-]+))(?:\s[^<>]*?)?(?<!/)>([^<]+)</\1\s*>", blank)
                if norm(m[2]) == norm(col) and m[3].strip()]
        els = [e for e in parse(text).iter() if isinstance(e.tag, str) and norm(etree.QName(e).localname) == norm(col)
               and not len(e) and (e.text or "").strip()]
        if len(hits) != len(els) or any(html.unescape(m[3]).replace("\r\n", "\n") != e.text for m, e in zip(hits, els)):
            fail(f"{group}/{col}: cannot edit safely (CDATA or comments inside the value); change this field by hand")
        out, pos, n = [], 0, 0
        for m, e in zip(hits, els):
            up = e.getparent()
            if up is None or norm(etree.QName(up).localname) != norm(group):
                continue
            old = html.unescape(m[3])
            new = change(old, row["action"].strip().lower(), (row.get("arg") or "").strip())
            if new != old:
                out += [text[pos:m.start(3)], html.escape(new, quote=False)]
                pos = m.end(3)
                n += 1
        text = "".join(out) + text[pos:]
        done.append(f"{group}/{col}: {row['action']} {row.get('arg') or ''} changed {n} value(s) (approved by {row['approved_by'].strip()})")
    return text, done


def load_plan(path: str | None) -> list[dict]:
    if not path:
        return []
    with open(path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    need = {"group", "column", "action", "arg", "approved_by"}
    if not rows or not need <= set(rows[0]):
        fail(f"{path}: needs the columns {','.join(sorted(need))}")
    for r in rows:
        if not (r["approved_by"] or "").strip():
            fail(f"{path}: {r['group']}/{r['column']} has no approved_by, and this action changes data")
        action = (r["action"] or "").strip().lower()
        if action not in ("trim", "amount", "date"):
            fail(f"{path}: unknown action {r['action']!r}; use trim, amount or date")
        if action == "trim" and not re.fullmatch(r"\s*[1-9]\d*\s*", r["arg"] or ""):
            fail(f"{path}: trim needs a length in arg")
        if action == "date" and (r["arg"] or "").count(">") != 1:
            fail(f"{path}: date needs FROM>TO in arg, such as %m/%d/%Y>%Y-%m-%d")
    return rows


def cmd_repair(a) -> int:
    src = Path(a.file)
    raw = src.read_bytes()
    plan = load_plan(a.plan)
    text, done, enc = fix_text(raw)
    try:
        parse(text)
    except etree.XMLSyntaxError as e:
        fail(f"{src.name} still cannot be parsed at line {e.lineno}: {re.sub(r' *[(]<string>.*', '', str(e))}. "
             "This needs a person, or a fresh file from the sender.")
    if plan:
        text, more = apply_plan(text, plan)
        parse(text)
        done += more
    if not done:
        print("nothing to repair in this file")
        return 0
    data = text.encode(enc, errors="xmlcharrefreplace")
    out = new_dir(a.out, src) / f"{src.stem}{'.TESTONLY' if plan else '.repaired'}.xml"
    write_new(out, data)
    mf = out.parent / "repair-manifest.csv"
    fresh = not mf.exists()
    with open(mf, "a", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        if fresh:
            w.writerow(["when", "source", "sha256_before", "output", "sha256_after", "changes"])
        w.writerow([dt.datetime.now().astimezone().isoformat(timespec="seconds"), src.name, hashlib.sha256(raw).hexdigest(),
                    out.name, hashlib.sha256(data).hexdigest(), " | ".join(done)])
    print("\n".join("  " + d for d in done))
    print(f"wrote {out}\nThe original is unchanged. Scan the new file before you use it.")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="xml-triage", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan", help="find the cause; changes nothing")
    s.add_argument("files", nargs="+")
    s.add_argument("--log", nargs="+", help="the failed job's log(s)")
    s.add_argument("--limits", help="CSV: group,column,limit")
    s.add_argument("--out", help="write the findings to this CSV")
    s.set_defaults(fn=cmd_scan)
    s = sub.add_parser("limits", help="collect the field limits named in logs")
    s.add_argument("--log", nargs="+", required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_limits)
    s = sub.add_parser("extract", help="write one record as its own file")
    s.add_argument("file")
    s.add_argument("--record", type=int, required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_extract)
    s = sub.add_parser("repair", help="write a repaired copy in a new folder")
    s.add_argument("file")
    s.add_argument("--out", required=True)
    s.add_argument("--plan", help="CSV: group,column,action,arg,approved_by (trim, amount, date)")
    s.set_defaults(fn=cmd_repair)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (OSError, csv.Error) as e:
        fail(str(e))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
