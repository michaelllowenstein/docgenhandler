"""Pre-flight checks and safe repairs for Word-authored xPression templates
(the "xPression for Word" / xDesign authoring path), as opposed to the
Print_Request data documents `preflight.py` already covers.

Where `preflight.py` validates the XML a template will be fed, `wordkit`
validates the .docx a template is AUTHORED from before it goes anywhere
near xDesign on 23.4. The two stay separate modules because they check
different artifacts at different points in the pipeline, but share the
same Finding/FileResult shapes, the same CODES/explain/report machinery,
and the same CLI conventions (`dgh pf word-scan`, `dgh pf word-fix`).

Added 14 December 2026, folded in from a standalone prototype (`xmigrate`)
built before this repository's structure was in view. Nothing here was
duplicated: `preflight.py`'s `binary_extensions` list still treats .docx
as an opaque binary for OUTPUT verification (`dgh pf verify` / `compare`);
this module is the missing piece for checking a Word template's own
internals before it is imported, which nothing in docgenplus/xpkit covered.

A .docx is a zip of XML parts. This only needs zipfile + xml.etree (no
lxml, no python-docx) because the checks are structural (tracked changes,
content controls, field codes, embedded objects) rather than semantic.

Finding codes: WD001-WD003 hard failures (not fixable), WD004-WD010
content issues (most fixable), WD011-WD012 informational.
"""
from __future__ import annotations

import io
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional
from xml.etree import ElementTree as ET

from .preflight import CODES, Finding, FileResult

WD_CODES = {
    "WD001": ("error", "Legacy binary .doc (or not a valid zip/OOXML package). Most importers, "
                       "xDesign included, only understand OOXML (.docx)."),
    "WD002": ("error", "An internal XML part failed to parse. The file is corrupt at the XML "
                       "level, not just incompatible; every other WD finding for it is incomplete."),
    "WD003": ("error", "Embedded OLE object(s) or embedding part(s) (e.g. a pasted spreadsheet). "
                       "A classic hard-failure cause on import."),
    "WD004": ("warning", "Macro-enabled document (.docm/.dotm). Some importers refuse these "
                         "outright or strip the macros unpredictably."),
    "WD005": ("warning", "Unresolved tracked changes (w:ins/w:del). Importers that read raw XML "
                         "do not resolve them, so pending edits can show up as duplicated or garbled text."),
    "WD006": ("warning", "Content control(s) / structured document tag(s) (w:sdt). Form fields and "
                         "rich-text wrappers often confuse a simple paragraph/run walker."),
    "WD007": ("warning", "Dynamic field code(s) (PAGE, DATE, TOC, MERGEFIELD, ...). An importer that "
                         "reads runs literally sees the field code, not the cached display text."),
    "WD008": ("warning", "Content control bound to a custom XML data island (w:dataBinding). Not "
                         "auto-fixed: confirm whether xDesign's importer resolves the bound value or "
                         "needs the literal cached text instead."),
    "WD009": ("warning", "Merged-cell or nested table markup. A frequent source of 'imports but "
                         "looks wrong' results; not auto-fixed, flattening changes meaning."),
    "WD010": ("warning", "Raw control character(s) in text."),
    "WD011": ("warning", "Curly quotes / em-dash / ellipsis outside plain ASCII. Some font sets or "
                         "import paths do not carry these glyphs."),
    "WD012": ("warning", "Font inventory (informational): cross-check against what is installed on "
                         "the 23.4 render box."),
}
CODES.update(WD_CODES)

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
NSMAP = {
    "w": W_NS,
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "mc": "http://schemas.openxmlformats.org/markup-compatibility/2006",
    "wp": "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing",
    "o": "urn:schemas-microsoft-com:office:office",
    "v": "urn:schemas-microsoft-com:vml",
}
for _prefix, _uri in NSMAP.items():
    ET.register_namespace(_prefix, _uri)


def qn(tag: str) -> str:
    prefix, local = tag.split(":", 1)
    return f"{{{NSMAP[prefix]}}}{local}"


CONTENT_PARTS = (
    "word/document.xml",
    "word/header1.xml", "word/header2.xml", "word/header3.xml",
    "word/footer1.xml", "word/footer2.xml", "word/footer3.xml",
)
XML_PARTS = CONTENT_PARTS + ("word/comments.xml", "word/styles.xml")
WORD_EXTS = {".docx", ".docm", ".dotx", ".dotm", ".doc"}


@dataclass
class WordPackage:
    """A .docx opened for inspection and, optionally, in-place repair."""

    source_path: Path
    trees: dict = field(default_factory=dict)
    raw_parts: dict = field(default_factory=dict)
    namelist: list = field(default_factory=list)
    is_legacy_doc: bool = False
    is_macro_enabled: bool = False
    unparseable_parts: list = field(default_factory=list)

    @classmethod
    def open(cls, path: Path) -> "WordPackage":
        pkg = cls(source_path=path)
        suffix = path.suffix.lower()
        pkg.is_macro_enabled = suffix in (".docm", ".dotm")
        if suffix == ".doc" or not zipfile.is_zipfile(path):
            pkg.is_legacy_doc = True
            return pkg
        with zipfile.ZipFile(path, "r") as zf:
            pkg.namelist = zf.namelist()
            for name in pkg.namelist:
                data = zf.read(name)
                if name in XML_PARTS:
                    try:
                        pkg.trees[name] = ET.ElementTree(ET.fromstring(data))
                        continue
                    except ET.ParseError as exc:
                        pkg.unparseable_parts.append((name, str(exc)))
                pkg.raw_parts[name] = data
        return pkg

    def tree(self, part: str):
        return self.trees.get(part)

    def content_trees(self):
        for name in CONTENT_PARTS:
            t = self.trees.get(name)
            if t is not None:
                yield name, t

    def save(self, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name in self.namelist:
                data = (ET.tostring(self.trees[name].getroot(), encoding="UTF-8", xml_declaration=True)
                       if name in self.trees else self.raw_parts[name])
                zf.writestr(name, data)
        dest.write_bytes(buf.getvalue())

    def copy_unmodified(self, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.source_path, dest)


# --------------------------------------------------------------------------- rules

@dataclass
class _Rule:
    code: str
    check: Callable[[WordPackage], list]        # -> list[dict] each {message, count}
    fix: Optional[Callable[[WordPackage], bool]] = None

    @property
    def fixable(self) -> bool:
        return self.fix is not None


_RULES: list[_Rule] = []


def _register(code, check, fix=None):
    _RULES.append(_Rule(code, check, fix))


def _check_legacy(pkg):
    return [{"message": "Legacy binary .doc (or not a valid zip/OOXML package)."}] if pkg.is_legacy_doc else []


_register("WD001", _check_legacy)


def _check_unparseable(pkg):
    if not pkg.unparseable_parts:
        return []
    names = ", ".join(n for n, _ in pkg.unparseable_parts)
    return [{"message": f"{len(pkg.unparseable_parts)} internal XML part(s) failed to parse: {names}"}]


_register("WD002", _check_unparseable)


def _check_ole(pkg):
    count = sum(len(list(t.getroot().iter(qn("w:object")))) for _, t in pkg.content_trees())
    ole_parts = [n for n in pkg.namelist if "embeddings/" in n or n.endswith(".bin")]
    if not count and not ole_parts:
        return []
    return [{"message": f"{count} w:object reference(s), {len(ole_parts)} embedding part(s)."}]


_register("WD003", _check_ole)


def _check_macro(pkg):
    return [{"message": "Macro-enabled (.docm/.dotm)."}] if pkg.is_macro_enabled else []


_register("WD004", _check_macro)


def _find_tracked(pkg):
    return [(name, el) for name, t in pkg.content_trees()
            for tag in ("ins", "del") for el in t.getroot().iter(qn(f"w:{tag}"))]


def _check_tracked(pkg):
    hits = _find_tracked(pkg)
    return [{"message": f"{len(hits)} tracked-change element(s) (insertions/deletions)."}] if hits else []


def _fix_tracked(pkg) -> bool:
    changed = False
    for _, t in pkg.content_trees():
        for parent in t.getroot().iter():
            for child in list(parent):
                if child.tag == qn("w:ins"):
                    idx = list(parent).index(child)
                    for i, sub in enumerate(list(child)):
                        parent.insert(idx + i, sub)
                    parent.remove(child)
                    changed = True
                elif child.tag == qn("w:del"):
                    parent.remove(child)
                    changed = True
    return changed


_register("WD005", _check_tracked, _fix_tracked)


def _check_sdt(pkg):
    count = sum(len(list(t.getroot().iter(qn("w:sdt")))) for _, t in pkg.content_trees())
    return [{"message": f"{count} content control(s) (w:sdt)."}] if count else []


def _fix_sdt(pkg) -> bool:
    changed = False
    for _, t in pkg.content_trees():
        for parent in t.getroot().iter():
            for child in list(parent):
                if child.tag == qn("w:sdt"):
                    content = child.find(qn("w:sdtContent"))
                    idx = list(parent).index(child)
                    if content is not None:
                        for i, sub in enumerate(list(content)):
                            parent.insert(idx + i, sub)
                    parent.remove(child)
                    changed = True
    return changed


_register("WD006", _check_sdt, _fix_sdt)


def _check_fields(pkg):
    count = 0
    for _, t in pkg.content_trees():
        root = t.getroot()
        count += len(list(root.iter(qn("w:fldSimple"))))
        count += len(list(root.iter(qn("w:instrText"))))
    return [{"message": f"{count} field-code element(s) (e.g. PAGE, DATE, TOC, MERGEFIELD)."}] if count else []


def _fix_fields(pkg) -> bool:
    """Collapse field machinery to its cached literal text, operating only on
    the direct run (w:r) children of each w:p -- so it can only ever remove
    individual runs, never a whole paragraph."""
    changed = False
    for _, t in pkg.content_trees():
        for p in t.getroot().iter(qn("w:p")):
            for child in list(p):
                if child.tag == qn("w:fldSimple"):
                    idx = list(p).index(child)
                    for i, sub in enumerate(list(child)):
                        p.insert(idx + i, sub)
                    p.remove(child)
                    changed = True
            in_field = False
            for el in list(p):
                if el.tag != qn("w:r"):
                    continue
                fldchar = el.find(qn("w:fldChar"))
                instr = el.find(qn("w:instrText"))
                if fldchar is not None:
                    ftype = fldchar.get(qn("w:fldCharType"))
                    if ftype == "begin":
                        in_field = True
                        p.remove(el)
                        changed = True
                        continue
                    if ftype in ("separate", "end"):
                        if ftype == "separate":
                            in_field = False
                        p.remove(el)
                        changed = True
                        continue
                if instr is not None and in_field:
                    p.remove(el)
                    changed = True
    return changed


_register("WD007", _check_fields, _fix_fields)


def _check_databinding(pkg):
    hits = []
    for _, t in pkg.content_trees():
        for sdt in t.getroot().iter(qn("w:sdt")):
            db = sdt.find(f"{qn('w:sdtPr')}/{qn('w:dataBinding')}")
            if db is not None:
                hits.append(db.get(qn("w:xpath")) or "?")
    if not hits:
        return []
    shown = "; ".join(hits[:5]) + (f" (+{len(hits) - 5} more)" if len(hits) > 5 else "")
    return [{"message": f"{len(hits)} data-bound content control(s): {shown}"}]


_register("WD008", _check_databinding)  # not fixable: see CODES note


def _check_tables(pkg):
    merges = nested = 0
    for _, t in pkg.content_trees():
        root = t.getroot()
        merges += len(list(root.iter(qn("w:vMerge")))) + len(list(root.iter(qn("w:gridSpan"))))
        for tbl in root.iter(qn("w:tbl")):
            nested += len(list(tbl.iter(qn("w:tbl")))) - 1
    if not merges and not nested:
        return []
    return [{"message": f"{merges} merged-cell marker(s), {nested} nested table(s)."}]


_register("WD009", _check_tables)  # not fixable: flattening changes meaning


_CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _check_ctrl(pkg):
    count = sum(1 for _, t in pkg.content_trees() for el in t.getroot().iter(qn("w:t"))
               if el.text and _CTRL_RE.search(el.text))
    return [{"message": f"{count} text run(s) with raw control characters."}] if count else []


def _fix_ctrl(pkg) -> bool:
    changed = False
    for _, t in pkg.content_trees():
        for el in t.getroot().iter(qn("w:t")):
            if el.text and _CTRL_RE.search(el.text):
                el.text = _CTRL_RE.sub("", el.text)
                changed = True
    return changed


_register("WD010", _check_ctrl, _fix_ctrl)

_SMART_MAP = {"‘": "'", "’": "'", "“": '"', "”": '"',
             "–": "-", "—": "--", "…": "...", " ": " "}
_SMART_RE = re.compile("[" + "".join(_SMART_MAP) + "]")


def _check_smart(pkg):
    count = sum(1 for _, t in pkg.content_trees() for el in t.getroot().iter(qn("w:t"))
               if el.text and _SMART_RE.search(el.text))
    return [{"message": f"{count} text run(s) with curly quotes/dashes/ellipsis."}] if count else []


def _fix_smart(pkg) -> bool:
    changed = False
    for _, t in pkg.content_trees():
        for el in t.getroot().iter(qn("w:t")):
            if el.text and _SMART_RE.search(el.text):
                el.text = _SMART_RE.sub(lambda m: _SMART_MAP[m.group(0)], el.text)
                changed = True
    return changed


_register("WD011", _check_smart, _fix_smart)


def _check_fonts(pkg):
    fonts = set()
    for _, t in pkg.content_trees():
        for rfonts in t.getroot().iter(qn("w:rFonts")):
            for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
                v = rfonts.get(qn(attr))
                if v:
                    fonts.add(v)
    return [{"message": f"Fonts referenced: {', '.join(sorted(fonts))}"}] if fonts else []


_register("WD012", _check_fonts)


# --------------------------------------------------------------------------- config

def _disabled(cfg: dict) -> set[str]:
    return set((cfg or {}).get("word", {}).get("disable", []))


def word_files(paths: list[str | Path]) -> list[Path]:
    out: list[Path] = []
    for p in paths:
        path = Path(p)
        if path.is_dir():
            out += sorted(f for f in path.rglob("*") if f.is_file() and f.suffix.lower() in WORD_EXTS)
        elif path.is_file():
            out.append(path)
    return out


def scan_file(path: Path, cfg: dict | None = None) -> FileResult:
    disabled = _disabled(cfg)
    r = FileResult(path=str(path))
    try:
        pkg = WordPackage.open(path)
    except Exception as exc:  # noqa: BLE001 - report, never crash the batch
        r.findings.append(Finding("WD002", f"could not open/parse file: {exc}", file=str(path)))
        return r
    for rule in _RULES:
        if rule.code in disabled:
            continue
        for hit in rule.check(pkg):
            r.findings.append(Finding(rule.code, hit["message"], file=str(path)))
    return r


def scan_paths(paths: list[str | Path], cfg: dict | None = None) -> list[FileResult]:
    return [scan_file(f, cfg) for f in word_files(paths)]


def fix_file(path: Path, dest: Path, cfg: dict | None = None) -> tuple[bool, FileResult]:
    """Apply every fixable rule, write the corrected copy to dest, and
    return (changed, remaining) where remaining is a FileResult re-checked
    against the fixed output -- so what's left is exactly what still needs
    a human look in xDesign or Word."""
    disabled = _disabled(cfg)
    pkg = WordPackage.open(path)
    if pkg.is_legacy_doc:
        pkg.copy_unmodified(dest)
        remaining = FileResult(path=str(dest),
                               findings=[Finding("WD001", "legacy .doc -- needs manual re-save as .docx",
                                                file=str(dest))])
        return False, remaining
    changed = False
    for rule in _RULES:
        if rule.fixable and rule.code not in disabled:
            if rule.fix(pkg):
                changed = True
    pkg.save(dest)
    remaining = scan_file(dest, cfg)
    return changed, remaining


def fix_paths(paths: list[str | Path], out: Path, cfg: dict | None = None) -> dict:
    fixed_count = 0
    results: list[FileResult] = []
    for f in word_files(paths):
        dest = out / f.name
        changed, remaining = fix_file(f, dest, cfg)
        if changed:
            fixed_count += 1
        results.append(remaining)
    return {"files": len(results), "fixed": fixed_count, "results": results}
