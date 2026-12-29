"""xml-triage on synthetic input only. Run: python -m unittest tests.test_xml_triage -v"""
import csv
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "xml-triage.py"
SCAN63 = "9" * 63
REC = ("<Print_Request><Header><Letter_Code>L1</Letter_Code></Header><Calculated><Scanline>{s}</Scanline>"
       "</Calculated><Correspondence><Amount_8>{a}</Amount_8><Note>{n}</Note></Correspondence></Print_Request>")
LOG731 = ('2026-12-03 13:51:00.000 [W_1] 1 ERROR - data exception: string data, right truncation ; size limit: 50 '
          'table: "CALCULATED_1796143898576" column: SCANLINE\n')
LOGFMT = ("2026-12-21 02:10:00.000 [W_1] 1 ERROR - Error encountered while formatting variable "
          "[CORRESPONDENCE.AMOUNT_8] value incompatible with format [#,#.#]\n")


def doc(*recs):
    return '<?xml version="1.0" encoding="UTF-8"?>\r\n<Print_Requests>\r\n' + "\r\n".join(recs) + "\r\n</Print_Requests>\r\n"


class T(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)
        (self.d / "in").mkdir()

    def put(self, name, data):
        p = self.d / name
        p.write_bytes(data if isinstance(data, bytes) else data.encode())
        return p

    def go(self, *args):
        r = subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True)
        return r.returncode, r.stdout + r.stderr

    def test_731_shape_names_record_and_owner_without_the_value(self):
        f = self.put("in/a.xml", doc(REC.format(s="9" * 50, a="1", n="x"), REC.format(s=SCAN63, a="1", n="x")))
        rc, out = self.go("scan", f, "--log", self.put("j.log", LOG731))
        self.assertEqual(rc, 1)
        self.assertIn("Calculated/Scanline  x1  (record 2,", out)
        self.assertIn("63 characters, limit 50", out)
        self.assertIn("DEFINITION", out)
        self.assertNotIn(SCAN63, out)

    def test_missing_class_blames_the_server(self):
        f = self.put("in/a.xml", doc(REC.format(s="1", a="1", n="x")))
        rc, out = self.go("scan", f, "--log", self.put("j.log", "Caused by: java.lang.NoClassDefFoundError: org.jdom.JDOMException\n"))
        self.assertEqual(rc, 1)
        self.assertIn("Verdict: the log shows a missing Java class", out)

    def test_template_failures_are_not_blamed_on_the_xml(self):
        f = self.put("in/a.xml", doc(REC.format(s="1", a="1", n="x")))
        log = ('CompositionEngineException: Cannot enter synchronized block because "html" is null\n'
               "FindBDTException: Unable to retrieve the category for the BDT.\n")
        rc, out = self.go("scan", f, "--log", self.put("j.log", log))
        self.assertEqual(rc, 1)
        self.assertEqual(out.count("TEMPLATE: probably"), 2)
        self.assertNotIn("no failure pattern", out)

    def test_format_shape(self):
        f = self.put("in/a.xml", doc(REC.format(s="1", a="$1,234.50", n="x")))
        _, out = self.go("scan", f, "--log", self.put("j.log", LOGFMT))
        self.assertIn("shape $9,999.99, format [#,#.#]", out)
        self.assertNotIn("1,234.50", out)

    def test_no_limits_is_said(self):
        rc, out = self.go("scan", self.put("in/a.xml", doc(REC.format(s=SCAN63, a="1", n="x"))))
        self.assertEqual(rc, 0)
        self.assertIn("lengths were NOT checked", out)

    def test_same_column_in_another_group_is_not_blamed(self):
        f = self.put("in/a.xml", doc(REC.format(s="1", a="1", n="x").replace("<Letter_Code>L1</Letter_Code>", f"<Scanline>{SCAN63}</Scanline>")))
        _, out = self.go("scan", f, "--log", self.put("j.log", LOG731))
        self.assertNotIn("TOO_LONG", out)
        self.assertIn("check the data source mapping", out)

    def test_safe_repair_changes_only_the_bad_bytes(self):
        good = doc(REC.format(s="1", a="1", n="Smith &amp; Co"))
        bad = good.replace("Smith &amp; Co", "Smith & Co\x0b\u2019s&nbsp;x").encode("cp1252")
        f = self.put("in/a.xml", bad)
        rc, out = self.go("scan", f)
        for code in ("ENCODING", "CONTROL_CHAR", "BARE_AMPERSAND", "HTML_ENTITY"):
            self.assertIn(code, out)
        rc, out = self.go("repair", f, "--out", self.d / "out")
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.d / "out/a.repaired.xml").read_bytes(),
                         good.replace("Smith &amp; Co", "Smith &amp; Co\u2019s&#160;x").encode())
        self.assertEqual(f.read_bytes(), bad)
        self.assertEqual(self.go("scan", self.d / "out/a.repaired.xml")[0], 0)

    def test_cdata_is_left_alone(self):
        src = doc(REC.format(s="1", a="1", n="<![CDATA[a & b]]>"))
        rc, out = self.go("repair", self.put("in/a.xml", src), "--out", self.d / "out")
        self.assertIn("nothing to repair", out)

    def test_plan_edits_named_values_only(self):
        src = doc(REC.format(s=SCAN63, a="$1,234.50", n="x"), REC.format(s="1", a="n/a", n="<![CDATA[<Amount_8>$1</Amount_8>]]>"))
        plan = self.put("plan.csv", "group,column,action,arg,approved_by\nCalculated,Scanline,trim,50,M\nCorrespondence,Amount_8,amount,,M\n")
        rc, out = self.go("repair", self.put("in/a.xml", src), "--out", self.d / "out", "--plan", plan)
        self.assertEqual(rc, 0, out)
        self.assertEqual((self.d / "out/a.TESTONLY.xml").read_bytes().decode(),
                         src.replace(SCAN63, "9" * 50).replace(">$1,234.50<", ">1234.50<"))
        with open(self.d / "out/repair-manifest.csv", newline="") as fh:
            self.assertEqual(len(list(csv.DictReader(fh))), 1)

    def test_plan_without_approval_is_refused(self):
        plan = self.put("plan.csv", "group,column,action,arg,approved_by\nCalculated,Scanline,trim,50,\n")
        rc, out = self.go("repair", self.put("in/a.xml", doc(REC.format(s=SCAN63, a="1", n="x"))), "--out", self.d / "out", "--plan", plan)
        self.assertEqual(rc, 2)
        self.assertFalse((self.d / "out").exists())

    def test_refuses_source_folder_and_overwrite(self):
        f = self.put("in/a.xml", doc(REC.format(s="1", a="1", n="a & b")))
        self.assertEqual(self.go("repair", f, "--out", self.d / "in")[0], 2)
        self.assertEqual(self.go("repair", f, "--out", self.d / "in/sub")[0], 2)
        self.assertEqual(self.go("repair", f, "--out", self.d / "out")[0], 0)
        self.assertEqual(self.go("repair", f, "--out", self.d / "out")[0], 2)

    def test_cut_off_file_is_not_repaired(self):
        f = self.put("in/a.xml", doc(REC.format(s="1", a="1", n="x"))[:150])
        out = self.go("scan", f)[1]
        self.assertIn("CUT_OFF", out)
        self.assertIn("get a corrected file from the sender", out)
        self.assertEqual(self.go("repair", f, "--out", self.d / "out")[0], 2)

    def test_extract_one_record(self):
        f = self.put("in/a.xml", doc(*(REC.format(s=str(i), a="1", n="x") for i in range(1, 4))))
        self.assertEqual(self.go("extract", f, "--record", 2, "--out", self.d / "out")[0], 0)
        t = (self.d / "out/a.record2.xml").read_text()
        self.assertEqual(t.count("<Print_Request>"), 1)
        self.assertIn("<Scanline>2<", t)


if __name__ == "__main__":
    unittest.main()
