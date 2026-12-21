"""1.1.9: dgh soap (web-service contract drift). Synthetic data only: the WSDLs, requests and log under
tests/fixtures/soap use invented example.invalid namespaces and are not OpenText's real contracts."""
from __future__ import annotations

import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from lxml import etree

from docgenhandler import cli, soap

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "soap"
NEW_NS = "http://example.invalid/docsvc/v23"
OLD_NS = "http://example.invalid/docsvc/legacy"


def run(*argv) -> tuple[int, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main(list(argv))
    return rc, out.getvalue() + err.getvalue()


class SoapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.old = soap.build_contract(FIX / "old.wsdl")
        self.new = soap.build_contract(FIX / "new.wsdl")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def reviewed_map(self) -> dict:
        _, m = soap.diff_contracts(self.old, self.new)
        for a in m["add"]:
            a["value"] = "SYNTH_CATEGORY"
        return m

    def test_contract_resolves_url_import_saved_beside_wsdl(self):
        self.assertEqual(self.new["unresolved_imports"], [])
        el = self.new["elements"][f"{{{NEW_NS}}}publishAndReturnDocument"]
        kids = [d["name"] for d in self.new["types"][el["type"]]["children"]]
        self.assertEqual(kids, ["documentName", "category", "outputProfileName", "customerData"])
        self.assertEqual(self.new["operations"]["publishAndReturnDocument"]["soapAction"],
                         "urn:v23:publishAndReturnDocument")

    def test_diff_finds_namespace_rename_removal_required_addition_endpoint(self):
        items, m = soap.diff_contracts(self.old, self.new)
        kinds = {i["kind"] for i in items}
        for k in ("NAMESPACE", "ELEMENT_RENAMED?", "ELEMENT_REMOVED", "ELEMENT_ADDED_REQUIRED", "ENDPOINT",
                  "SOAPACTION"):
            self.assertIn(k, kinds)
        self.assertEqual(m["namespaces"], {OLD_NS: NEW_NS})
        self.assertEqual(m["rename"], {"publishAndReturnDocument/outputProfile": "outputProfileName"})
        self.assertIsNone(m["add"][0]["value"])  # never invents a value

    def test_check_classifies_old_shaped_request(self):
        rows = soap.check_files([FIX / "requests"], self.new)
        by = {Path(r["file"]).name: r for r in rows}
        codes = {x["code"] for x in by["app-001.xml"]["findings"]}
        self.assertTrue({"NAMESPACE", "UNEXPECTED_ELEMENT", "MISSING_REQUIRED"} <= codes)
        self.assertEqual(by["app-002.http"]["wrapper"], "http")
        self.assertIn("SOAPACTION", {x["code"] for x in by["app-002.http"]["findings"]})
        self.assertEqual(by["app-003-broken.xml"]["findings"][0]["code"], "PARSE")
        # the old contract accepts the old request
        ok = soap.check_files([FIX / "requests" / "app-001.xml"], self.old)
        self.assertEqual(ok[0]["status"], "PASS")

    def test_check_never_prints_values(self):
        rc, out = run("soap", "check", str(FIX / "requests"), "--contract", str(FIX / "new.wsdl"))
        self.assertEqual(rc, 1)
        self.assertNotIn("SYNTH-0001", out)
        self.assertNotIn("SYNTH_APPLICATION", out)

    def test_fix_repairs_to_pass_keeps_values_and_originals(self):
        before = (FIX / "requests" / "app-001.xml").read_bytes()
        m = self.reviewed_map()
        m["reorder"] = True
        rows = soap.fix_files([FIX / "requests"], m, self.tmp / "out", self.new)
        by = {Path(r["file"]).name: r for r in rows}
        self.assertEqual(by["app-001.xml"]["after"], "PASS")
        self.assertEqual(by["app-002.http"]["after"], "PASS")
        self.assertEqual(by["app-003-broken.xml"]["after"], "NOT FIXED")
        self.assertEqual((FIX / "requests" / "app-001.xml").read_bytes(), before)
        root = etree.parse(str(self.tmp / "out" / "app-001.xml")).getroot()
        op = root.find(f".//{{{NEW_NS}}}publishAndReturnDocument")
        self.assertEqual([etree.QName(k).localname for k in op],
                         ["documentName", "category", "outputProfileName", "customerData"])
        self.assertEqual(op.findtext(f".//{{{NEW_NS}}}recordKey"), "SYNTH-0001")
        self.assertIsNone(root.find(f".//{{{OLD_NS}}}documentName"))
        self.assertEqual(root.nsmap.get("sch"), NEW_NS)  # prefix kept
        diff = (self.tmp / "out" / "app-001.xml.diff").read_text()
        self.assertNotIn("SYNTH-0001", diff)
        self.assertIn("…", diff)
        self.assertTrue((self.tmp / "out" / "fix-manifest.csv").exists())

    def test_fix_null_required_value_is_not_written_and_stays_failing(self):
        _, m = soap.diff_contracts(self.old, self.new)
        rows = soap.fix_files([FIX / "requests" / "app-001.xml"], m, self.tmp / "o", self.new)
        self.assertTrue(rows[0]["after"].startswith("STILL FAILING"))
        self.assertIn("MISSING_REQUIRED", rows[0]["after"])

    def test_fix_refuses_source_folder(self):
        rc, out = run("soap", "fix", str(FIX / "requests"), "--map", str(self._map_file()),
                      "--out", str(FIX / "requests" / "x"))
        self.assertEqual(rc, 2)
        self.assertFalse((FIX / "requests" / "x").exists())

    def _map_file(self) -> Path:
        p = self.tmp / "map.json"
        p.write_text(json.dumps(self.reviewed_map()))
        return p

    def test_soap_version_conversion(self):
        m = {"soap_version": "1.2"}
        root, _, _ = soap.parse_request(FIX / "requests" / "app-001.xml")
        new, changes = soap.apply_map(root, m, None)
        self.assertEqual(etree.QName(new).namespace, soap.ENV12)
        self.assertTrue(any("SOAP 1.1 -> 1.2" in c for c in changes))

    def test_logscan_clusters_and_derives_map_hints_and_extracts(self):
        r = soap.logscan([FIX / "server.log"], extract=self.tmp / "ex")
        kinds = {c["kind"]: c["count"] for c in r["clusters"]}
        self.assertEqual(kinds["WRAPPER_MISMATCH"], 2)
        self.assertIn("UNEXPECTED_ELEMENT", kinds)
        self.assertIn("NOT_FOUND_ENDPOINT", kinds)
        self.assertEqual(r["map_hints"]["namespaces"], {OLD_NS: NEW_NS})
        self.assertEqual(r["map_hints"]["rename"], {"outputProfile": "outputProfileName"})
        self.assertEqual(len(r["extracted"]), 1)
        self.assertEqual(r["extracted"][0]["fault"], "UNEXPECTED_ELEMENT")
        rows = soap.fix_files([self.tmp / "ex"], {**self.reviewed_map(), "reorder": True}, self.tmp / "fx", self.new)
        self.assertEqual(rows[0]["after"], "PASS")

    def test_logscan_liberty_timestamp_and_since(self):
        log = self.tmp / "messages.log"
        log.write_text("[12/20/26, 9:00:00:000 EST] 0001 x W Cannot find dispatch method for {urn:a}op\n"
                       "[12/21/26, 9:00:00:000 EST] 0001 x W Cannot find dispatch method for {urn:a}op\n")
        r = soap.logscan([log], since="2026-12-21")
        self.assertEqual(r["clusters"][0]["count"], 1)
        self.assertEqual(r["clusters"][0]["first_ts"], "2026-12-21 09:00:00")

    def test_callers_finds_old_contract_terms_not_standard_namespaces(self):
        src = self.tmp / "src"
        src.mkdir()
        (src / "Client.java").write_text(
            'String url = "http://legacy-host.example.invalid:8080/xFramework/services/DocService";\n'
            f'QName q = new QName("{OLD_NS}", "publishAndReturnDocument");\n'
            'String env = "http://schemas.xmlsoap.org/soap/envelope/";\n')
        rows = soap.callers([src], self.old)
        kinds = {r["kind"] for r in rows}
        self.assertTrue({"endpoint-url", "namespace", "operation"} <= kinds)
        self.assertFalse(any("schemas.xmlsoap.org" in r["match"] for r in rows))

    def test_cli_end_to_end(self):
        c46, c23, mp = self.tmp / "c46.json", self.tmp / "c23.json", self.tmp / "map.json"
        self.assertEqual(run("soap", "contract", str(FIX / "old.wsdl"), "--out", str(c46))[0], 0)
        self.assertEqual(run("soap", "contract", str(FIX / "new.wsdl"), "--out", str(c23))[0], 0)
        rc, out = run("soap", "diff", str(c46), str(c23), "--map", str(mp))
        self.assertEqual(rc, 1)
        self.assertIn("ELEMENT_ADDED_REQUIRED", out)
        m = json.loads(mp.read_text())
        m["add"][0]["value"] = "SYNTH_CATEGORY"
        mp.write_text(json.dumps(m))
        rc, out = run("soap", "fix", str(FIX / "requests" / "app-001.xml"), "--map", str(mp),
                      "--contract", str(c23), "--out", str(self.tmp / "fixed"))
        self.assertEqual(rc, 0, out)
        rc, out = run("soap", "check", str(self.tmp / "fixed" / "app-001.xml"), "--contract", str(c23))
        self.assertEqual(rc, 0, out)


if __name__ == "__main__":
    unittest.main()
