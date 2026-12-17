"""Positive and negative controls for the core toolkit (ported from docgenplus). Run: python3 -m unittest -v"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from docgenhandler import cli, config, inventory, tracker, xmlkit  # noqa: E402

try:
    from reportlab.lib.pagesizes import letter
    from reportlab.pdfgen import canvas
except ImportError:
    canvas = None

POPPLER = all(shutil.which(t) for t in ("pdfinfo", "pdftotext", "pdftoppm", "pdffonts"))

POLICY_A = """<?xml version="1.0"?>
<p:policy xmlns:p="urn:example:policy">
  <p:holder id="42">Renée Roy</p:holder>
  <!-- legacy comment -->
  <p:premium>123.40</p:premium>
  <p:GeneratedAt>2026-12-01T10:00:00</p:GeneratedAt>
  <p:rider>Accidental death</p:rider>
</p:policy>"""

# same document, different prefix, different whitespace, different timestamp
POLICY_A_EQUIV = """<?xml version="1.0"?><pol:policy xmlns:pol="urn:example:policy"><pol:holder id="42">Renée Roy</pol:holder><pol:premium>123.40</pol:premium><pol:GeneratedAt>2026-12-09T08:00:00</pol:GeneratedAt><pol:rider>Accidental death</pol:rider></pol:policy>"""

# upgrade regressions: rounding, empty mapping, namespace drift, dropped rider
POLICY_B = """<?xml version="1.0"?>
<p:policy xmlns:p="urn:example:policy" xmlns:q="urn:example:policy:v2">
  <p:holder id="42"></p:holder>
  <p:premium>123</p:premium>
  <p:GeneratedAt>2026-12-09T08:00:00</p:GeneratedAt>
  <q:extra/>
</p:policy>"""

XSD = """<?xml version="1.0"?>
<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema" targetNamespace="urn:example:policy"
           xmlns="urn:example:policy" elementFormDefault="qualified">
  <xs:element name="policy"><xs:complexType><xs:sequence>
    <xs:element name="holder"><xs:complexType><xs:simpleContent><xs:extension base="xs:string">
      <xs:attribute name="id" type="xs:integer" use="required"/></xs:extension></xs:simpleContent></xs:complexType></xs:element>
    <xs:element name="premium" type="xs:decimal"/>
    <xs:element name="GeneratedAt" type="xs:dateTime"/>
    <xs:element name="rider" type="xs:string" minOccurs="0" maxOccurs="unbounded"/>
  </xs:sequence></xs:complexType></xs:element>
</xs:schema>"""

XSL_GOOD = """<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
  xmlns:p="urn:example:policy">
  <xsl:output method="text"/>
  <xsl:template match="/p:policy">Holder: <xsl:value-of select="p:holder"/>
Premium: <xsl:value-of select="format-number(p:premium, '0.00')"/>
<xsl:if test="p:rider"> Rider: <xsl:value-of select="p:rider"/></xsl:if>
  </xsl:template>
</xsl:stylesheet>"""

XSL_BAD = """<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform"
  xmlns:p="urn:example:policy">
  <xsl:template match="/p:policy">
    <out code="{pol:code}"><xsl:value-of select="p:holder["/></out>
    <xsl:if test="pol:active = 'Y'">yes</xsl:if>
  </xsl:template>
</xsl:stylesheet>"""

RULES = """
[compare]
template_pattern = 'T\\d{3}'
raster_dpi = 72
[xml.namespaces]
p = "urn:example:policy"
[[mask.xml]]
name = "gen"
xpath = "//p:GeneratedAt"
[[mask.text]]
name = "date"
pattern = '\\d{4}-\\d{2}-\\d{2}'
replace = "<DATE>"
"""


def pdf(path: Path, lines: list[str], font: str = "Helvetica", offset: int = 0) -> None:
    c = canvas.Canvas(str(path), pagesize=letter, invariant=1)
    c.setFont(font, 12)
    for i, line in enumerate(lines):
        c.drawString(72 + offset, 720 - 18 * i, line)
    c.showPage()
    c.save()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dgh-test-"))

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write(self, rel: str, text: str) -> Path:
        p = self.tmp / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8", newline="")
        return p


class XmlTests(Base):
    def test_validate_ok_and_schema_error(self):
        xsd = self.write("p.xsd", XSD)
        self.assertEqual(xmlkit.validate(self.write("a.xml", POLICY_A), xsd), [])
        bad = self.write("b.xml", POLICY_A.replace("123.40", "12,340"))
        problems = xmlkit.validate(bad, xsd)
        self.assertEqual(problems[0].kind, "schema")
        self.assertIn("premium", problems[0].message)

    def test_malformed(self):
        problems = xmlkit.validate(self.write("m.xml", "<a><b></a>"))
        self.assertEqual(problems[0].kind, "malformed")

    def test_no_entity_expansion(self):
        evil = '<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>'
        tree = xmlkit.parse(self.write("e.xml", evil))
        self.assertNotIn("root:", "".join(tree.getroot().itertext()))

    def test_prefix_whitespace_comment_and_mask_are_equal(self):
        opts = xmlkit.XmlOptions(masks=["//p:GeneratedAt"], namespaces={"p": "urn:example:policy"})
        r = xmlkit.diff_files(self.write("a.xml", POLICY_A), self.write("b.xml", POLICY_A_EQUIV), opts)
        self.assertTrue(r["equal"], r["differences"])
        self.assertEqual(r["masked_nodes"], {"baseline": 1, "candidate": 1})

    def test_unmasked_timestamp_differs(self):
        r = xmlkit.diff_files(self.write("a.xml", POLICY_A), self.write("b.xml", POLICY_A_EQUIV))
        self.assertFalse(r["equal"])

    def test_regressions_get_root_cause_hints(self):
        opts = xmlkit.XmlOptions(masks=["//p:GeneratedAt"], namespaces={"p": "urn:example:policy"})
        r = xmlkit.diff_files(self.write("a.xml", POLICY_A), self.write("b.xml", POLICY_B), opts)
        self.assertFalse(r["equal"])
        hints = set(r["suggested_root_causes"])
        self.assertTrue({"field_mapping", "rounding_precision", "conditional_logic"} <= hints, r)
        paths = {d["path"] for d in r["differences"]}
        self.assertIn("/policy[1]/holder[1]/text()", paths)
        self.assertIn("/policy[1]/premium[1]/text()", paths)

    def test_namespace_drift(self):
        a = self.write("a.xml", '<r xmlns="urn:v1"><x>1</x></r>')
        b = self.write("b.xml", '<r xmlns="urn:v1"><x xmlns="urn:v2">1</x></r>')
        r = xmlkit.diff_files(a, b)
        self.assertEqual(r["suggested_root_causes"], ["namespace_drift"])


class XslTests(Base):
    def test_good_stylesheet_lints_and_runs(self):
        xsl = self.write("t.xsl", XSL_GOOD)
        self.assertEqual(xmlkit.lint_xsl(xsl)["problems"], [])
        out = self.tmp / "out.txt"
        xmlkit.transform(xsl, self.write("a.xml", POLICY_A), out)
        self.assertIn("Premium: 123.40", out.read_text())

    def test_bad_stylesheet(self):
        result = xmlkit.lint_xsl(self.write("bad.xsl", XSL_BAD))
        kinds = [p["kind"] for p in result["problems"]]
        self.assertIn("xpath", kinds)
        self.assertEqual(kinds.count("namespace"), 2)  # AVT {pol:code} and test="pol:active"

    def test_xslt2_flagged_for_saxon(self):
        xsl = self.write("v2.xsl", XSL_GOOD.replace('version="1.0"', 'version="2.0"'))
        self.assertEqual([p["kind"] for p in xmlkit.lint_xsl(xsl)["problems"]], ["warning"])


class CompareTests(Base):
    def make_tree(self, name: str, xml: str, txt: str) -> Path:
        self.write(f"{name}/T001/scenario-1.xml", xml)
        self.write(f"{name}/T002/scenario-1.txt", txt)
        self.write(f"{name}/.complete", "2\n")
        return self.tmp / name

    def run_cli(self, *args: str) -> int:
        return cli.main(list(args))

    def test_equivalent_trees_pass_with_masks_and_crlf(self):
        rules = self.write("rules.toml", RULES)
        b = self.make_tree("base", POLICY_A, "Run 2026-12-01\nTotal 10.00\n")
        c = self.make_tree("cand", POLICY_A_EQUIV, "Run 2026-12-09\r\nTotal 10.00\r\n")
        self.assertEqual(self.run_cli("compare", str(b), str(c), "--out", str(self.tmp / "r"),
                                      "--rules", str(rules)), 0)
        report = json.loads((self.tmp / "r/parity.json").read_text())
        self.assertEqual(sorted(report["templates"]), ["T001", "T002"])

    def test_differences_are_reported_per_template(self):
        rules = self.write("rules.toml", RULES)
        b = self.make_tree("base", POLICY_A, "Total 10.00\n")
        c = self.make_tree("cand", POLICY_B, "Total 10.0\n")
        self.write("cand/T003/new.txt", "x")
        self.assertEqual(self.run_cli("compare", str(b), str(c), "--out", str(self.tmp / "r"),
                                      "--rules", str(rules)), 1)
        report = json.loads((self.tmp / "r/parity.json").read_text())
        self.assertEqual(report["templates"]["T001"]["issues"], {"xml_changed": 1})
        self.assertEqual(report["templates"]["T002"]["issues"], {"text_changed": 1})
        self.assertEqual(report["templates"]["T003"]["issues"], {"unexpected_document": 1})
        self.assertTrue((self.tmp / "r/artifacts/T002/scenario-1.txt/text.diff").exists())

    def test_one_bad_document_does_not_sink_the_run(self):
        b = self.make_tree("base", POLICY_A, "ok\n")
        c = self.make_tree("cand", "<broken>", "ok\n")
        self.assertEqual(self.run_cli("compare", str(b), str(c), "--out", str(self.tmp / "r")), 2)
        report = json.loads((self.tmp / "r/parity.json").read_text())
        self.assertEqual(len(report["documents"]), 2)
        self.assertEqual(report["errors"], 1)

    def test_existing_report_dir_is_exit_2(self):
        b = self.make_tree("base", POLICY_A, "ok\n")
        (self.tmp / "r").mkdir()
        self.assertEqual(self.run_cli("compare", str(b), str(b), "--out", str(self.tmp / "r")), 2)


@unittest.skipUnless(canvas and POPPLER, "needs reportlab and Poppler")
class PdfTests(Base):
    def run_compare(self, extra_rules: str = "", **variant) -> dict:
        rules = self.write("rules.toml", RULES + extra_rules)
        base, cand = self.tmp / "base/T010", self.tmp / "cand/T010"
        base.mkdir(parents=True)
        cand.mkdir(parents=True)
        pdf(base / "notice.pdf", ["Policy notice", "Issued 2026-12-01", "Premium $123.40"])
        lines = variant.get("lines", ["Policy notice", "Issued 2026-12-09", "Premium $123.40"])
        pdf(cand / "notice.pdf", lines, variant.get("font", "Helvetica"), variant.get("offset", 0))
        out = self.tmp / "r"
        code = cli.main(["compare", str(self.tmp / "base"), str(self.tmp / "cand"), "--out", str(out),
                         "--rules", str(rules)])
        report = json.loads((out / "parity.json").read_text())
        report["exit"] = code
        return report

    def test_masked_date_only(self):
        r = self.run_compare()
        # text masks hide the date; the raster still sees the changed glyphs (a few dozen pixels)
        self.assertEqual(r["documents"][0]["issues"], ["page_raster_changed"])
        self.assertLess(r["documents"][0]["raster"][0]["pixels"], 500)

    def test_region_mask_blanks_the_date(self):
        # second line is drawn at y=702pt from the bottom of a 792pt page -> ~90pt from the top
        region = '\n[[mask.region]]\nname = "issued"\nbox = [60, 75, 300, 95]\n'
        r = self.run_compare(region)
        self.assertEqual(r["documents"][0]["issues"], [], r["documents"][0])
        self.assertEqual(r["exit"], 0)

    def test_font_substitution(self):
        r = self.run_compare(font="Times-Roman")
        self.assertIn("fonts_changed", r["documents"][0]["issues"])

    def test_wording_change(self):
        r = self.run_compare(lines=["Policy notice", "Issued 2026-12-09", "Premium $123.00"])
        doc = r["documents"][0]
        self.assertIn("text_changed", doc["issues"])
        self.assertTrue(any("123.00" in line for line in doc["diff"]))


class TrackerTests(Base):
    def test_expand(self):
        self.assertEqual(tracker.expand("T001-T003;T010"), ["T001", "T002", "T003", "T010"])
        self.assertEqual(tracker.expand("AAL-008-AAL-010"), ["AAL-008", "AAL-009", "AAL-010"])

    def test_status_states_and_register_lint(self):
        work = self.tmp / "track"
        tracker.init(work, tracker.expand("T001-T005"))
        tracker.write_csv(work / "defects.csv", [
            {"id": "D001", "templates": "T002", "root_cause": "rounding_precision", "severity": "high",
             "status": "open", "opened": "2026-12-15"},
            {"id": "D002", "templates": "T003", "root_cause": "field_mapping", "severity": "high",
             "status": "fixed", "opened": "2026-12-15"},
            {"id": "D003", "templates": "T099", "root_cause": "typo", "severity": "high", "status": "open"},
        ], tracker.DEFECT_COLS)
        report = {
            "schema": "docgenplus.parity/2", "generated": "2026-12-16T10:00:00+00:00",
            "templates": {
                "T001": {"documents": 3, "failing": 0, "errors": 0, "issues": {}},
                "T002": {"documents": 3, "failing": 1, "errors": 0, "issues": {"text_changed": 1}},
                "T003": {"documents": 3, "failing": 0, "errors": 0, "issues": {}},
                "T004": {"documents": 3, "failing": 2, "errors": 0, "issues": {"xml_changed": 2}},
            },
        }
        rp = self.write("run1/parity.json", json.dumps(report))
        result = tracker.run_status(work, [rp], self.tmp / "status")
        rows = {r["template_id"]: r["state"] for r in tracker.read_csv(self.tmp / "status/status.csv")}
        self.assertEqual(rows, {"T001": "passed", "T002": "defect_open", "T003": "retest",
                                "T004": "needs_triage", "T005": "not_run"})
        problems = "\n".join(result["defect_problems"])
        self.assertIn("D003: root_cause 'typo'", problems)
        self.assertIn("T099", problems)
        self.assertIn("D002: fixed without fix_ref", problems)
        self.assertIn("1 of 5 templates pass", (self.tmp / "status/status.md").read_text())


class NormalizeTests(Base):
    def test_json_keeps_exact_decimals_and_namespace(self):
        src = self.write("c.json", '{"name": "Renée", "premium": 123.40, "policy": "P-1"}')
        out = self.tmp / "c.xml"
        self.assertEqual(cli.main(["normalize", str(src), str(out), "--root", "customer",
                                   "--ns", "urn:example:customer"]), 0)
        text = out.read_text(encoding="utf-8")
        self.assertIn("<premium>123.40</premium>", text)
        self.assertIn('xmlns="urn:example:customer"', text)

    def test_csv_with_bom(self):
        src = self.tmp / "c.csv"
        src.write_bytes("﻿name,premium\nRenée,10.50\n".encode("utf-8"))
        out = self.tmp / "c.xml"
        self.assertEqual(cli.main(["normalize", str(src), str(out), "--fields", "name,premium"]), 0)
        self.assertIn("<name>Renée</name>", out.read_text(encoding="utf-8"))


DOCLIST = """\ufeffDOCUMENT_ID,NAME,CATEGORY_NAME,NEEDS_COMPILE,NEEDS_MIGRATION,LAST_MODIFIED_TIME,DOC_KIND,CHECKED_OUT_BY
0,NULL,NULL,1,1,21:47.0,Document,NULL
10,WLX1001,Policies_Cat,0,1,13:36.8,Document,NULL
11,WLX1001 - Backup 9-7-2021,Policies_Cat,1,1,08:56.6,Document,NULL
12,WLX1001 - Before CHG-2774,Policies_Cat,1,1,08:56.6,Document,NULL
13,WLX1001-PreNY,Policies_Cat,1,1,08:56.6,Document,NULL
14,WLX1001_SAM,Policies_Cat,1,1,08:56.6,Document,NULL
20,ATTESTATION_LETTER,Correspondences_Cat,0,1,55:43.6,Document,NULL
21,WITHDRAWAL_CONFIRMATION_19089 - NEW for LOB,Correspondences_Cat,0,1,55:43.6,Document,NULL
22,BILL_NOTICE_18012_backupPreMLTA,Correspondences_Cat,1,0,55:43.6,Document,NULL
23,LIFE_EOB_27228-12-08-25,Correspondences_Cat,1,0,55:43.6,Document,NULL
30,Samtest_Pol,Policies_Cat,0,1,55:43.6,Document,NULL
"""


class InventoryTests(Base):
    def run_import(self) -> dict:
        src = self.write("list.csv", DOCLIST)
        out = self.tmp / "inv"
        self.assertEqual(cli.main(["inventory", "import", str(src), "--out", str(out)]), 0)
        return {r["document_id"]: r for r in tracker.read_csv(out / "documents.csv")} | {
            "_profile": (out / "profile.md").read_text(), "_inventory": tracker.read_csv(out / "inventory.csv")}

    def test_roles_families_and_refs(self):
        d = self.run_import()
        self.assertEqual({k: d[k]["role"] for k in ("0", "10", "11", "12", "13", "20", "21", "22", "23", "30")},
                         {"0": "invalid", "10": "production", "11": "backup", "12": "backup", "13": "backup",
                          "20": "production", "21": "variant", "22": "backup", "23": "backup", "30": "test"})
        self.assertEqual({d[k]["family"] for k in ("10", "11", "12", "13", "14")}, {"WLX1001", "WLX1001_SAM"})
        self.assertEqual(d["12"]["change_refs"], "CHG-2774")
        self.assertEqual(d["23"]["change_refs"], "")          # LIFE_27228 is a document code, not a ticket
        self.assertEqual(d["11"]["snapshot_date"], "2021-09-07")
        self.assertEqual(d["13"]["jurisdiction"], "NY")
        self.assertEqual(d["14"]["possible_copy_of"], "WLX1001")
        self.assertEqual(d["21"]["family"], "WITHDRAWAL_CONFIRMATION_19089")

    def test_quality_findings_and_tracker_handoff(self):
        d = self.run_import()
        self.assertIn("placeholder", d["_profile"])
        self.assertIn("timestamps have no date", d["_profile"])
        self.assertIn("CHECKED_OUT_BY is empty", d["_profile"])
        ids = [r["template_id"] for r in d["_inventory"]]
        self.assertEqual(sorted(ids), ["ATTESTATION_LETTER", "WLX1001", "WLX1001_SAM"])

    def test_column_mapping_error_is_clear(self):
        src = self.write("other.csv", "doc,title\n1,A\n")
        self.assertEqual(cli.main(["inventory", "import", str(src), "--out", str(self.tmp / "x")]), 2)
        rules = self.write("r.toml", '[inventory]\nid = "doc"\nname = "title"\nflags = []\n')
        self.assertEqual(cli.main(["inventory", "import", str(src), "--out", str(self.tmp / "y"),
                                   "--rules", str(rules)]), 0)


class BenchmarkTests(Base):
    def test_synthetic_doclist_benchmark(self):
        bench = ROOT / "benchmarks" / "doclist"
        data, gold = self.tmp / "d.csv", self.tmp / "g.csv"
        subprocess.run([sys.executable, str(bench / "generate.py"), str(data), str(gold)], check=True)
        out = subprocess.run([sys.executable, str(bench / "run.py"), str(data), str(gold)],
                             check=True, capture_output=True, text=True).stdout
        report = json.loads(out)
        # Regression floor, not an accuracy claim: the generator includes known-hard names.
        self.assertGreaterEqual(report["role_accuracy"], 0.95)
        self.assertGreaterEqual(report["family_accuracy"], 0.95)
        self.assertEqual(report["roles"]["backup"]["precision"], 1.0)


if __name__ == "__main__":
    unittest.main()
