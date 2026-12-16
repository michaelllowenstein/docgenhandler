"""Compare a baseline export tree with a candidate export tree.

Differences from scripts/compare.py (kept for the demo):
- recursive trees, keyed by relative path, rolled up to a template ID
- one bad document becomes an 'error' row instead of aborting the run
- TXT, PDF and XML content checks; other formats by bytes only
- masking rules for expected differences (dates, run IDs, build stamps)
- unified diff excerpts, PDF font inventory, pixel-tolerant raster diff
Exit codes: 0 pass, 1 differences, 2 input/tool errors (report still written).
"""
from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from . import doctor, xmlkit
from .config import Rules

try:
    from PIL import Image, ImageChops
except ImportError:  # raster falls back to exact hashes
    Image = None

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._ -]*")


def inventory(root: Path, rules: Rules) -> dict[str, Path]:
    if not root.is_dir() or root.is_symlink():
        raise ValueError(f"Expected a directory: {root}")
    allowed = {e.lower() for e in rules.extensions + rules.binary_extensions}
    files: dict[str, Path] = {}
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part.startswith(".") for part in rel.parts):
            continue  # .complete markers, hidden files
        if path.is_symlink():
            raise ValueError(f"Symlink in export: {rel}")
        if path.is_dir():
            continue
        if not all(NAME.fullmatch(p) for p in rel.parts) or path.suffix[1:].lower() not in allowed:
            raise ValueError(f"Unexpected export entry: {rel}")
        files[rel.as_posix()] = path
    if not files:
        raise ValueError(f"No documents in {root}")
    return files


def sha(path: Path) -> str:
    with path.open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def run(*args: str, timeout: int = 120) -> tuple[bytes, str]:
    proc = subprocess.run(args, capture_output=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"{args[0]} exit {proc.returncode}: {proc.stderr.decode(errors='replace').strip()[:300]}")
    return proc.stdout, proc.stderr.decode(errors="replace").strip()


def mask_text(text: str, rules: Rules, template: str) -> tuple[str, list[str]]:
    applied = []
    for m in rules.masks_for(template):
        text, n = m.pattern.subn(m.replace, text)
        if n:
            applied.append(f"{m.name}x{n}")
    return text, applied


def text_of(path: Path, rules: Rules) -> str:
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    text = raw.decode("utf-8")  # UnicodeDecodeError -> error row
    if rules.newline == "normalize":
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


POPPLER_MISSING = "Poppler not installed: PDF text and pages read with pypdf; fonts and raster not checked"


def _poppler() -> bool:
    return shutil.which("pdfinfo") is not None and shutil.which("pdftotext") is not None


def _pypdf():
    try:
        import pypdf
        return pypdf
    except ImportError:
        raise RuntimeError("PDF compare needs Poppler (pdfinfo, pdftotext) or pypdf. "
                           "Install one: pip install pypdf  (or add Poppler's bin folder to PATH)") from None


def pdf_pages(path: Path) -> tuple[int, list[str]]:
    if not _poppler():
        return len(_pypdf().PdfReader(str(path)).pages), [POPPLER_MISSING]
    out, err = run("pdfinfo", str(path))
    m = re.search(r"^Pages:\s+(\d+)$", out.decode("utf-8", "replace"), re.M)
    if not m:
        raise ValueError("pdfinfo reported no page count")
    return int(m[1]), [err] if err else []


def pdf_text(path: Path) -> tuple[str, list[str]]:
    if not _poppler():
        reader = _pypdf().PdfReader(str(path))
        return "\n\f".join((pg.extract_text() or "") for pg in reader.pages), [POPPLER_MISSING]
    out, err = run("pdftotext", "-layout", "-enc", "UTF-8", str(path), "-")
    return out.decode("utf-8"), [err] if err else []


def pdf_fonts(path: Path) -> dict[str, str]:
    out, _ = run("pdffonts", str(path))
    fonts: dict[str, str] = {}
    lines = out.decode("utf-8", "replace").splitlines()
    for line in lines[2:]:
        cols = line.split()
        if len(cols) < 6:
            continue
        # name type [encoding] emb sub uni object ID: the emb/sub/uni flags sit before "object ID"
        name = re.sub(r"^[A-Z]{6}\+", "", cols[0])
        emb = cols[-5]
        ftype = " ".join(cols[1:-6]) if len(cols) > 7 else cols[1]
        fonts[name] = f"{ftype} enc={cols[-6]} emb={emb}"
    return fonts


def rasterize(path: Path, dpi: int, workdir: Path, tag: str) -> list[Path]:
    prefix = workdir / tag
    run("pdftoppm", "-r", str(dpi), "-png", str(path), str(prefix), timeout=600)
    return sorted(workdir.glob(f"{tag}-*.png"))


def blank_regions(img, regions, page: int, dpi: int):
    from PIL import ImageDraw
    scale = dpi / 72.0
    draw = ImageDraw.Draw(img)
    for r in regions:
        if r.page in (0, page):
            x0, y0, x1, y1 = (v * scale for v in r.box)
            draw.rectangle([x0, y0, x1, y1], fill=(255, 255, 255))
    return img


def raster_compare(left: Path, right: Path, rules: Rules, diff_dir: Path | None,
                   regions: list | None = None) -> list[dict]:
    pages = []
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        a, b = rasterize(left, rules.raster_dpi, work, "b"), rasterize(right, rules.raster_dpi, work, "c")
        for n, (pa, pb) in enumerate(zip(a, b), start=1):
            if Image is None:
                same = sha(pa) == sha(pb)
                pages.append({"page": n, "changed": not same, "ratio": None if same else 1.0})
                continue
            ia, ib = Image.open(pa).convert("RGB"), Image.open(pb).convert("RGB")
            if regions:
                ia = blank_regions(ia, regions, n, rules.raster_dpi)
                ib = blank_regions(ib, regions, n, rules.raster_dpi)
            if ia.size != ib.size:
                pages.append({"page": n, "changed": True, "ratio": 1.0, "note": f"size {ia.size} vs {ib.size}"})
                continue
            delta = ImageChops.difference(ia, ib).convert("L")
            mask = delta.point(lambda v: 255 if v > rules.pixel_threshold else 0)
            changed = mask.histogram()[255]
            ratio = changed / (ia.size[0] * ia.size[1])
            entry = {"page": n, "changed": changed > rules.raster_max_pixels, "pixels": changed,
                     "ratio": round(ratio, 6)}
            if entry["changed"] and diff_dir is not None:
                bbox = mask.getbbox()
                entry["bbox"] = list(bbox) if bbox else None
                overlay = Image.blend(ia, ib, 0.5)
                red = Image.new("RGB", ia.size, (220, 0, 0))
                overlay.paste(red, mask=mask)
                diff_dir.mkdir(parents=True, exist_ok=True)
                out = diff_dir / f"page-{n:03d}.png"
                overlay.save(out)
                entry["image"] = str(out)
            pages.append(entry)
    return pages


def unified(a: str, b: str, rules: Rules, name: str) -> list[str]:
    return list(difflib.unified_diff(a.splitlines(), b.splitlines(), f"baseline/{name}", f"candidate/{name}",
                                     n=rules.diff_context, lineterm=""))


def compare_one(rel: str, left: Path, right: Path, rules: Rules, artifacts: Path | None) -> dict:
    template = rules.template_of(rel)
    row: dict = {"document": rel, "template": template, "issues": [], "warnings": []}
    issues = row["issues"]
    row["baseline_sha256"], row["candidate_sha256"] = sha(left), sha(right)
    row["bytes_equal"] = row["baseline_sha256"] == row["candidate_sha256"]
    ext = left.suffix[1:].lower()
    diff_dir = artifacts / rel if artifacts else None
    if row["bytes_equal"]:
        return row
    try:
        if ext in rules.binary_extensions:
            issues.append("bytes_changed")
            row["warnings"].append("binary format: content not inspected, review manually")
        elif ext == "xml":
            result = xmlkit.diff_files(left, right, rules.xml_options(template))
            if not result["equal"]:
                issues.append("xml_changed")
                row["xml"] = {k: result[k] for k in ("differences", "truncated", "suggested_root_causes", "masked_nodes")}
        elif ext == "txt":
            a, ma = mask_text(text_of(left, rules), rules, template)
            b, mb = mask_text(text_of(right, rules), rules, template)
            row["masks"] = sorted(set(ma + mb))
            if a != b:
                issues.append("text_changed")
                row["diff"] = unified(a, b, rules, rel)[:80]
        elif ext == "pdf":
            pa, wa = pdf_pages(left)
            pb, wb = pdf_pages(right)
            row["baseline_pages"], row["candidate_pages"] = pa, pb
            if max(pa, pb) > rules.max_pages:
                raise ValueError(f"page count above max_pages ({rules.max_pages})")
            if pa != pb:
                issues.append("page_count_changed")
            ta, wa2 = pdf_text(left)
            tb, wb2 = pdf_text(right)
            row["warnings"] += sorted(set(wa + wb + wa2 + wb2))
            if not ta.strip() and not tb.strip():
                row["warnings"].append("no extractable text: image-only PDF, raster check only")
            a, ma = mask_text(ta, rules, template)
            b, mb = mask_text(tb, rules, template)
            row["masks"] = sorted(set(ma + mb))
            if a != b:
                issues.append("text_changed")
                row["diff"] = unified(a, b, rules, rel)[:80]
            if rules.check_fonts and shutil.which("pdffonts"):
                fa, fb = pdf_fonts(left), pdf_fonts(right)
                if fa != fb:
                    issues.append("fonts_changed")
                    row["fonts"] = {
                        "removed": sorted(set(fa) - set(fb)),
                        "added": sorted(set(fb) - set(fa)),
                        "changed": sorted(k for k in set(fa) & set(fb) if fa[k] != fb[k]),
                    }
            if rules.raster_dpi and pa == pb and shutil.which("pdftoppm"):
                regions = rules.regions_for(template)
                if regions and Image is None:
                    row["warnings"].append("region masks need Pillow; raster compared without them")
                pages = raster_compare(left, right, rules, diff_dir, regions)
                changed = [p for p in pages if p["changed"]]
                if changed:
                    issues.append("page_raster_changed")
                    row["raster"] = changed
        else:
            issues.append("bytes_changed")
    except Exception as err:  # one document never sinks the run
        issues.append("error")
        row["error"] = f"{type(err).__name__}: {err}"
    if diff_dir is not None and row.get("diff"):
        diff_dir.mkdir(parents=True, exist_ok=True)
        (diff_dir / "text.diff").write_text("\n".join(row["diff"]) + "\n", encoding="utf-8")
    return row


def compare(baseline: Path, candidate: Path, rules: Rules, artifacts: Path | None = None) -> dict:
    started = time.monotonic()
    left, right = inventory(baseline, rules), inventory(candidate, rules)
    rows = []
    for rel in sorted(left.keys() | right.keys()):
        if rel not in left:
            rows.append({"document": rel, "template": rules.template_of(rel), "issues": ["unexpected_document"]})
        elif rel not in right:
            rows.append({"document": rel, "template": rules.template_of(rel), "issues": ["missing_document"]})
        else:
            rows.append(compare_one(rel, left[rel], right[rel], rules, artifacts))
    templates: dict[str, dict] = {}
    for r in rows:
        t = templates.setdefault(r["template"], {"documents": 0, "failing": 0, "errors": 0, "issues": {}})
        t["documents"] += 1
        if r["issues"]:
            t["failing"] += 1
        if "error" in r["issues"]:
            t["errors"] += 1
        for i in r["issues"]:
            t["issues"][i] = t["issues"].get(i, 0) + 1
    return {
        "schema": "docgenplus.parity/2",
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "baseline": str(baseline),
        "candidate": str(candidate),
        "rules": rules.source,
        "pass": all(not r["issues"] for r in rows),
        "errors": sum("error" in r["issues"] for r in rows),
        "elapsed_seconds": round(time.monotonic() - started, 3),
        "counts": {"baseline": len(left), "candidate": len(right), "templates": len(templates)},
        "templates": dict(sorted(templates.items())),
        "documents": rows,
        "environment": doctor.collect(),
    }


def markdown(report: dict) -> str:
    lines = [f"# Parity report {report['generated']}", "",
             f"Baseline `{report['baseline']}` vs candidate `{report['candidate']}`. "
             f"Result: **{'PASS' if report['pass'] else 'FAIL'}**, "
             f"{report['counts']['templates']} templates, {len(report['documents'])} documents, "
             f"{report['errors']} errors.", "",
             "| Template | Documents | Failing | Issues |", "| --- | --- | --- | --- |"]
    for tid, t in report["templates"].items():
        issues = ", ".join(f"{k} {v}" for k, v in sorted(t["issues"].items())) or "none"
        lines.append(f"| {tid} | {t['documents']} | {t['failing']} | {issues} |")
    return "\n".join(lines) + "\n"


def write_report(report: dict, out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "parity.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (out / "parity.md").write_text(markdown(report), encoding="utf-8")
