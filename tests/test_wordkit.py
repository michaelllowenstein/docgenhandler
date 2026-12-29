"""Positive and negative controls for wordkit (Word-authored xDesign templates). Run: python3 -m unittest -v"""
from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from docgenhandler import wordkit  # noqa: E402

CT = """<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
<Default Extension="xml" ContentType="application/xml"/>
<Override PartName="/word/document.xml"
  ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>
</Types>"""

RELS = """<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
<Relationship Id="rId1"
  Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
  Target="word/document.xml"/>
</Relationships>"""

W = ('xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"')


def _docx(path: Path, body: str) -> Path:
    doc = f"""<?xml version="1.0" encoding="UTF-8"?>
<w:document {W}><w:body>{body}</w:body></w:document>"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CT)
        z.writestr("_rels/.rels", RELS)
        z.writestr("word/document.xml", doc)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dgh-wordkit-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp)


class ScanTests(Base):
    def test_clean_document_has_no_findings(self):
        p = _docx(self.tmp / "clean.docx", "<w:p><w:r><w:t>Hello there.</w:t></w:r></w:p>")
        r = wordkit.scan_file(p)
        self.assertEqual(r.findings, [])
        self.assertTrue(r.ok)

    def test_tracked_changes_flagged(self):
        body = ('<w:p><w:ins w:id="1" w:author="A" w:date="2026-01-01T00:00:00Z">'
               '<w:r><w:t>added</w:t></w:r></w:ins><w:del w:id="2" w:author="A" w:date="2026-01-01T00:00:00Z">'
               '<w:r><w:delText>removed</w:delText></w:r></w:del></w:p>')
        p = _docx(self.tmp / "tracked.docx", body)
        r = wordkit.scan_file(p)
        self.assertEqual([f.code for f in r.findings], ["WD005"])

    def test_legacy_doc_flagged_and_not_fixable(self):
        p = self.tmp / "legacy.doc"
        p.write_bytes(b"\xd0\xcf\x11\xe0not really a word doc")
        r = wordkit.scan_file(p)
        self.assertEqual([f.code for f in r.findings], ["WD001"])

    def test_databinding_reports_xpath_not_just_generic_sdt(self):
        body = ('<w:p><w:sdt><w:sdtPr><w:dataBinding w:storeItemID="{x}" '
               'w:xpath="/*[local-name()=\'A\']/*[local-name()=\'B\']"/></w:sdtPr>'
               '<w:sdtContent><w:r><w:t>bound</w:t></w:r></w:sdtContent></w:sdt></w:p>')
        p = _docx(self.tmp / "bound.docx", body)
        codes = {f.code for f in wordkit.scan_file(p).findings}
        self.assertIn("WD006", codes)
        self.assertIn("WD008", codes)


class FixTests(Base):
    def test_field_fix_preserves_surrounding_paragraph_text(self):
        """Regression: an early version of this fixer matched fldChar with a
        descendant search and removed the whole enclosing <w:p>, wiping the
        rest of the paragraph's text. It must only ever remove the field's
        own runs."""
        body = ('<w:p><w:r><w:t>Policy Number: </w:t></w:r>'
               '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
               '<w:r><w:instrText xml:space="preserve"> MERGEFIELD PolicyNumber </w:instrText></w:r>'
               '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
               '<w:r><w:t>CPP-88213</w:t></w:r>'
               '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
               '<w:r><w:t>. End of sentence.</w:t></w:r></w:p>')
        src = _docx(self.tmp / "field.docx", body)
        dest = self.tmp / "field.fixed.docx"
        changed, remaining = wordkit.fix_file(src, dest)
        self.assertTrue(changed)
        self.assertEqual(remaining.findings, [])
        with zipfile.ZipFile(dest) as z:
            xml = z.read("word/document.xml").decode("utf-8")
        self.assertIn("Policy Number: ", xml)
        self.assertIn("CPP-88213", xml)
        self.assertIn("End of sentence.", xml)
        self.assertNotIn("fldChar", xml)

    def test_fix_leaves_unfixable_findings_for_review(self):
        body = '<w:p><w:tbl><w:tr><w:tc><w:tcPr><w:vMerge/></w:tcPr></w:tc></w:tr></w:tbl></w:p>'
        src = _docx(self.tmp / "table.docx", body)
        dest = self.tmp / "table.fixed.docx"
        changed, remaining = wordkit.fix_file(src, dest)
        self.assertFalse(changed)
        self.assertEqual([f.code for f in remaining.findings], ["WD009"])

    def test_legacy_doc_is_copied_unmodified_and_stays_flagged(self):
        src = self.tmp / "legacy.doc"
        src.write_bytes(b"\xd0\xcf\x11\xe0not really a word doc")
        dest = self.tmp / "legacy.fixed.doc"
        changed, remaining = wordkit.fix_file(src, dest)
        self.assertFalse(changed)
        self.assertEqual(dest.read_bytes(), src.read_bytes())
        self.assertEqual([f.code for f in remaining.findings], ["WD001"])


class CodesTests(unittest.TestCase):
    def test_wd_codes_registered_in_preflight_codes_for_explain(self):
        from docgenhandler import preflight
        for code in wordkit.WD_CODES:
            self.assertIn(code, preflight.CODES)
            preflight.explain(code)  # must not raise


if __name__ == "__main__":
    unittest.main()
