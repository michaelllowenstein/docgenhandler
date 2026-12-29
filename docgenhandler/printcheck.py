"""Print-vendor checks used by `dgh pf verify` and `dgh pf words` (CORE-670, CORE-671).

  PostScript   DSC facts (header, %%Pages, needed fonts) and conversion to PDF with Ghostscript,
               so a .ps pair is compared page by page like a PDF pair (CORE-670, Lob samples).
  Word boxes   word positions on a PDF page, top-left origin, in points (1/72 inch), from
               Poppler `pdftotext -bbox` (exact) or pypdf (approximate, one box per text run).
  Regions      a named box on a page (an envelope window, for example). The text block inside it
               must not move more than `tolerance` points from the baseline, and must stay
               inside the box (CORE-671, XBP envelope window).

Read-only: conversions are written to a temporary folder that is removed afterwards.
"""
from __future__ import annotations

import html
import re
import shutil
import subprocess
from pathlib import Path

GS_NAMES = ("gswin64c", "gswin32c", "gs")
WORD = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>')
PAGE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">')


# --------------------------------------------------------------------------- PostScript

def find_gs(cfg: dict | None = None) -> str | None:
    """Ghostscript executable: [ps] gs in the config, else gswin64c, gswin32c or gs on PATH."""
    explicit = ((cfg or {}).get("ps") or {}).get("gs")
    if explicit:
        return explicit if (shutil.which(explicit) or Path(explicit).exists()) else None
    for name in GS_NAMES:
        if shutil.which(name):
            return name
    return None


def ps_facts(p: Path) -> dict:
    """DSC header facts from the first and last 256 KB, plus a setpagedevice count over the whole file."""
    size = p.stat().st_size
    with p.open("rb") as fh:
        head = fh.read(256 * 1024)
        if size > 512 * 1024:
            fh.seek(size - 256 * 1024)
        tail = fh.read() if size > 256 * 1024 else b""
    text = (head + b"\n" + tail).decode("latin-1")
    first = text.split("\n", 1)[0].strip()
    m = re.search(r"^%!PS-Adobe-(\d+(?:\.\d+)?)", first)
    pages = None
    for pm in re.finditer(r"^%%Pages:\s*(\d+|\(atend\))", text, re.M):
        if pm.group(1).isdigit():
            pages = int(pm.group(1))
    fonts: set[str] = set()
    for block in re.finditer(r"^%%DocumentNeededResources:(.*(?:\n%%\+.*)*)", text, re.M):
        for ln in block.group(1).split("\n"):
            parts = ln.replace("%%+", "").split()
            if len(parts) >= 2 and parts[0] == "font":
                fonts.update(parts[1:])
    spd = 0
    with p.open("rb") as fh:
        token = b"setpagedevice"
        carry = b""
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            buf = carry + chunk
            spd += buf.count(token)
            carry = buf[-(len(token) - 1):]  # too short to hold a whole token, so nothing counts twice
    return {"header": first[:40], "dsc": m.group(1) if m else None, "pages": pages,
            "fonts": sorted(fonts), "setpagedevice": spd}


def ps_to_pdf(ps: Path, out: Path, gs: str, timeout: int = 600) -> Path:
    """Convert one PostScript file to PDF. -dSAFER keeps the file from touching anything else."""
    run = subprocess.run([gs, "-q", "-dSAFER", "-dBATCH", "-dNOPAUSE", "-sDEVICE=pdfwrite",
                          f"-sOutputFile={out}", str(ps)], capture_output=True, text=True, timeout=timeout)
    if run.returncode != 0 or not out.exists():
        raise RuntimeError(f"Ghostscript failed on {ps.name}: {(run.stderr or run.stdout).strip()[:300]}")
    return out


# --------------------------------------------------------------------------- word positions

def words(pdf: Path, page: int = 1) -> tuple[list[dict], str] | tuple[None, str]:
    """Words on one page as dicts x0, y0, x1, y1 (points, top-left origin) and text.

    Returns (words, method). method is 'poppler' (exact), 'pypdf' (approximate) or 'none'.
    """
    if shutil.which("pdftotext"):
        run = subprocess.run(["pdftotext", "-f", str(page), "-l", str(page), "-bbox", str(pdf), "-"],
                             capture_output=True, text=True, timeout=120)
        if run.returncode == 0:
            return [{"x0": float(a), "y0": float(b), "x1": float(c), "y1": float(d), "text": html.unescape(t)}
                    for a, b, c, d, t in WORD.findall(run.stdout)], "poppler"
    try:
        import pypdf  # type: ignore
    except ImportError:
        return None, "none"
    reader = pypdf.PdfReader(str(pdf))
    if page < 1 or page > len(reader.pages):
        return [], "pypdf"
    pg = reader.pages[page - 1]
    height = float(pg.mediabox.height)
    out: list[dict] = []

    def visit(text, cm, tm, font_dict, font_size):
        t = (text or "").strip()
        if not t:
            return
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        y = tm[4] * cm[1] + tm[5] * cm[3] + cm[5]
        size = abs(font_size * (tm[3] or 1) * (cm[3] or 1)) or 10.0
        out.append({"x0": x, "y0": height - y - size, "x1": x + 0.5 * size * len(t), "y1": height - y,
                    "text": t})

    pg.extract_text(visitor_text=visit)
    return out, "pypdf"


def block(ws: list[dict], box: list[float], margin: float = 0.0) -> dict | None:
    """Bounding box of the words whose centre falls inside box (grown by margin on every side)."""
    x0, y0, x1, y1 = box[0] - margin, box[1] - margin, box[2] + margin, box[3] + margin
    hit = [w for w in ws if x0 <= (w["x0"] + w["x1"]) / 2 <= x1 and y0 <= (w["y0"] + w["y1"]) / 2 <= y1]
    if not hit:
        return None
    return {"x0": min(w["x0"] for w in hit), "y0": min(w["y0"] for w in hit),
            "x1": max(w["x1"] for w in hit), "y1": max(w["y1"] for w in hit),
            "words": len(hit), "text": " ".join(w["text"] for w in hit)}


def region_problems(base_pdf: Path, cand_pdf: Path, regions: list[dict]) -> list[tuple[str, str]]:
    """(code, message) pairs for each configured region. VF013 = moved or crosses the edge, VF014 = not checked."""
    out: list[tuple[str, str]] = []
    cache: dict[tuple[Path, int], tuple] = {}

    def get(p: Path, page: int):
        if (p, page) not in cache:
            cache[(p, page)] = words(p, page)
        return cache[(p, page)]

    for r in regions:
        name = r.get("name", "region")
        page = int(r.get("page", 1))
        box = [float(v) for v in r["box"]]
        tol = float(r.get("tolerance", 2.0))
        margin = float(r.get("margin", 36.0))
        wa, method = get(base_pdf, page)
        wb, _ = get(cand_pdf, page)
        if wa is None or wb is None:
            out.append(("VF014", f"{name}: no word positions (install Poppler pdftotext or pypdf)"))
            continue
        approx = " (pypdf positions are approximate)" if method == "pypdf" else ""
        ba = block(wa, box)
        if ba is None:
            out.append(("VF013", f"{name}: baseline page {page} has no text inside box {box}; check the box"))
            continue
        bb = block(wb, box, margin)
        if bb is None:
            out.append(("VF013", f"{name}: candidate page {page} has no text within {margin:g} pt of the box"))
            continue
        dx = max(abs(ba["x0"] - bb["x0"]), abs(ba["x1"] - bb["x1"]))
        dy = max(abs(ba["y0"] - bb["y0"]), abs(ba["y1"] - bb["y1"]))
        if dx > tol or dy > tol:
            out.append(("VF013", f"{name}: block moved dx {dx:.1f} pt, dy {dy:.1f} pt (tolerance {tol:g}){approx}"))
        if bb["x0"] < box[0] or bb["y0"] < box[1] or bb["x1"] > box[2] or bb["y1"] > box[3]:
            out.append(("VF013", f"{name}: candidate text crosses the box edge: "
                                 f"[{bb['x0']:.1f}, {bb['y0']:.1f}, {bb['x1']:.1f}, {bb['y1']:.1f}] vs {box}{approx}"))
    return out
