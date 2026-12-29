"""Tests for 1.1.5: PostScript in pf verify (CORE-670), region checks and pf words (CORE-671),
and the new logscan signatures (CORE-707/710). PDFs and PostScript are written by hand, no extra packages."""
from __future__ import annotations

import importlib.util
import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from docgenhandler import cli, ops, preflight, printcheck


def write_pdf(path: Path, lines: list[tuple[float, float, str]], height: float = 792.0) -> Path:
    """One-page Letter PDF; lines are (x, y_from_top, text) in Helvetica 10 pt."""
    ops_ = "".join(f"BT /F1 10 Tf {x:.1f} {height - y:.1f} Td ({t}) Tj ET\n" for x, y, t in lines).encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 {height:g}] /Contents 4 0 R "
            f"/Resources << /Font << /F1 5 0 R >> >> >>".encode(),
            b"<< /Length " + str(len(ops_)).encode() + b" >>\nstream\n" + ops_ + b"endstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + o + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))
    return path


def write_ps(path: Path, text: str, pages: int = 1, fonts=("Helvetica",), header=True) -> Path:
    body = []
    for i in range(1, pages + 1):
        body.append(f"%%Page: {i} {i}\n/Helvetica findfont 12 scalefont setfont 72 700 moveto ({text} {i}) show showpage\n")
    head = "%!PS-Adobe-3.0\n" if header else "%!\n"
    head += f"%%Pages: {pages}\n%%DocumentNeededResources: font {fonts[0]}\n"
    head += "".join(f"%%+ font {f}\n" for f in fonts[1:])
    head += "%%EndComments\n<< /Duplex true >> setpagedevice\n"
    path.write_text(head + "".join(body) + "%%EOF\n", encoding="latin-1")
    return path


ADDRESS = [(90, 160, "JANE Q SAMPLE"), (90, 172, "123 MAIN STREET"), (90, 184, "SPRINGFIELD IL 62701")]
WINDOW = {"name": "window", "page": 1, "box": [80, 140, 340, 210], "tolerance": 2, "margin": 36}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dgh-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class PostScript(Base):
    def test_facts(self):
        f = printcheck.ps_facts(write_ps(self.tmp / "a.ps", "Hi", pages=2, fonts=("Helvetica", "Times-Roman")))
        self.assertEqual(f["dsc"], "3.0")
        self.assertEqual(f["pages"], 2)
        self.assertEqual(f["fonts"], ["Helvetica", "Times-Roman"])
        self.assertEqual(f["setpagedevice"], 1)

    def test_dsc_findings_without_ghostscript(self):
        a, b = self.tmp / "base", self.tmp / "cand"
        a.mkdir(); b.mkdir()
        write_ps(a / "L1.ps", "Hi", pages=1)
        write_ps(b / "L1.ps", "Hello", pages=2, fonts=("Courier",), header=False)
        cfg = {"ps": {"gs": str(self.tmp / "no-such-gs")}}
        codes = [f.code for r in preflight.verify_dirs(a, b, cfg) for f in r.findings]
        self.assertIn("VF011", codes)   # no header, fonts differ
        self.assertIn("VF006", codes)   # %%Pages 1 -> 2
        self.assertIn("VF012", codes)   # not converted

    @unittest.skipUnless(printcheck.find_gs(), "Ghostscript not installed")
    def test_converted_and_compared_as_pdf(self):
        a, b = self.tmp / "base", self.tmp / "cand"
        a.mkdir(); b.mkdir()
        write_ps(a / "L1.ps", "Policy", pages=1)
        write_ps(b / "L1.ps", "Policy", pages=1)
        same = [f.code for r in preflight.verify_dirs(a, b, {}) for f in r.findings]
        self.assertEqual(same, [])
        write_ps(b / "L1.ps", "Changed", pages=1)
        codes = [f.code for r in preflight.verify_dirs(a, b, {}) for f in r.findings]
        if shutil.which("pdftotext") or importlib.util.find_spec("pypdf"):  # a PDF text reader exists
            self.assertIn("VF008", codes)


HAVE_WORDS = bool(shutil.which("pdftotext") or importlib.util.find_spec("pypdf"))


@unittest.skipUnless(HAVE_WORDS, "no word-position reader (Poppler pdftotext or pypdf)")
class Regions(Base):
    def setUp(self):
        super().setUp()
        self.a, self.b = self.tmp / "base", self.tmp / "cand"
        self.a.mkdir(); self.b.mkdir()
        write_pdf(self.a / "letter.pdf", ADDRESS)

    def codes(self):
        cfg = {"pdf": {"regions": [WINDOW]}}
        return [f.code for r in preflight.verify_dirs(self.a, self.b, cfg) for f in r.findings]

    def test_same_position_passes(self):
        write_pdf(self.b / "letter.pdf", ADDRESS)
        self.assertNotIn("VF013", self.codes())

    def test_moved_block_is_reported(self):
        write_pdf(self.b / "letter.pdf", [(x + 6, y + 9, t) for x, y, t in ADDRESS])
        self.assertIn("VF013", self.codes())

    def test_block_crossing_window_edge(self):
        write_pdf(self.b / "letter.pdf", ADDRESS + [(90, 196, "LINE FOUR"), (90, 208, "LINE FIVE")])
        self.assertIn("VF013", self.codes())

    def test_words_command(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli.main(["pf", "words", str(self.a / "letter.pdf"), "--box", "80,140,340,210"])
        self.assertEqual(rc, 0)
        self.assertIn("SPRINGFIELD", buf.getvalue())


class LogscanSignatures(Base):
    def test_new_signatures_and_access_log_time(self):
        log = self.tmp / "http_access.log"
        log.write_text('10.1.2.3 - - [07/Dec/2026:10:45:12 -0600] "POST /xPressionSupport/services/x HTTP/1.1" 401 0\n'
                       '[12/9/26 11:02:09:000 CST] 0000004a x E Post_Batch robocopy ERROR 16 copying to Output\\policy\n'
                       '[12/9/26 11:02:10:000 CST] 0000004a x E D:\\Shared\\Policy.XML (The system cannot find the file)\n'
                       '[12/9/26 11:02:11:000 CST] 0000004a x E java.lang.NoClassDefFoundError: org/jdom/Element\n'
                       '[12/9/26 11:02:12:000 CST] 0000004a x I corrBatchJob_2 started\n')
        rep = ops.logscan([log])
        for k in ("xPressionSupport_auth", "robocopy_fatal", "PolicyXML_missing", "JDOM_missing", "corrBatchJob"):
            self.assertEqual(rep["counts"][k], 1, k)
        self.assertEqual(rep["first"]["xPressionSupport_auth"], "2026-12-07 10:45:12")

    def test_info_only_exits_zero(self):
        log = self.tmp / "x.log"
        log.write_text("[12/9/26 11:02:12:000 CST] 0000004a x I corrBatchJob_2 started\n")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli.main(["ops", "logscan", str(log)]), 0)
