"""CCM lab: design, author, compose, respond. Run: python3 -m unittest -v"""
from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from docgenhandler import cli, xmlkit  # noqa: E402
from docgenhandler.ccm import author, engine, model, respond  # noqa: E402
 
EXAMPLE = ROOT / "examples" / "ccm"


def run(*args: str) -> tuple[int, str]:
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli.main(list(args))
    return code, buf.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="ccm-test-"))
        self.pkg = EXAMPLE / "CLAIM_ACK.xml"
        self.records = EXAMPLE / "records"

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def package_v4(self) -> Path:
        """The 'upgraded' template: one wording change in a block."""
        src = (EXAMPLE / "CLAIM_ACK.txt").read_text().replace("version: 3", "version: 4").replace(
            "Please send it within 30 days.", "Please send it within 45 days.")
        out = self.tmp / "CLAIM_ACK_v4.xml"
        out.write_bytes(author.compile_text(src))
        return out


class DesignAndAuthor(Base):
    def test_example_compiles_to_the_committed_package(self):
        compiled = author.compile_text((EXAMPLE / "CLAIM_ACK.txt").read_text())
        self.assertEqual(compiled, self.pkg.read_bytes())
        self.assertEqual(model.lint(self.pkg), [])

    def test_lint_reports_bad_xpath_and_format(self):
        bad = self.tmp / "bad.xml"
        bad.write_text(self.pkg.read_text().replace("count(/record/claim/missing/item) &gt; 0", "count(/record/claim[")
                       .replace('format="money"', 'format="euro"'))
        problems = model.lint(bad)
        self.assertTrue(any("count(/record/claim[" in p["problem"] for p in problems), problems)
        self.assertTrue(any("unknown format 'euro'" in p["problem"] for p in problems), problems)

    def test_structural_errors(self):
        broken = self.tmp / "b.xml"
        broken.write_text(self.pkg.read_text().replace('block="closing"/>', 'block="nope"/>'))
        self.assertIn("needs an existing block", model.lint(broken)[0]["problem"])
        with self.assertRaises(author.AuthorError):
            author.compile_text("---\nid: X\nversion: 1\n---\n## option a\ntext\n")

    def test_rules_select_content(self):
        pkg = model.load(self.pkg)
        ohio = engine.render_text(engine.assemble(pkg, xmlkit.parse(self.records / "C1001.xml")))
        ny = engine.render_text(engine.assemble(pkg, xmlkit.parse(self.records / "C1002.xml")))
        self.assertIn("$12,500.50", ohio)
        self.assertIn("December 1, 2026", ohio)
        self.assertNotIn("New York", ohio)
        self.assertNotIn("expedited", ohio)
        self.assertIn("New York residents", ny)
        self.assertIn("certified death certificate", ny)
        self.assertIn("Dear Renée Roy,", ohio)

    def test_preview_cli_with_choice_and_edit(self):
        code, out = run("design", "preview", str(self.pkg), str(self.records / "C1002.xml"),
                        "--choose", "body=ack-standard,ack-expedited", "--edit", "note=Thank you.")
        self.assertEqual(code, 0)
        self.assertIn("expedited review", out)
        self.assertIn("Thank you.", out)
        self.assertNotIn("still need", out)

    def test_html_escapes_user_text(self):
        pkg = model.load(self.pkg)
        draft = engine.assemble(pkg, xmlkit.parse(self.records / "C1001.xml"), None,
                                {"note": "<script>alert(1)</script>"})
        self.assertNotIn("<script>", engine.render_html(draft))

    def test_rendering_is_deterministic(self):
        pkg = model.load(self.pkg)
        rec = xmlkit.parse(self.records / "C1002.xml")
        self.assertEqual(engine.render_html(engine.assemble(pkg, rec)), engine.render_html(engine.assemble(pkg, rec)))


class Compose(Base):
    def test_batch_with_reject_then_parity_against_upgrade(self):
        out3, out4 = self.tmp / "v3", self.tmp / "v4"
        fmt = ("--formats", "txt,xml")
        self.assertEqual(run("compose", str(self.pkg), str(self.records), "--out", str(out3), *fmt)[0], 1)
        self.assertEqual((out3 / ".complete").read_text(), "2\n")
        self.assertIn("C1003", (out3 / ".rejects.csv").read_text())
        run("compose", str(self.package_v4()), str(self.records), "--out", str(out4), *fmt)
        # the template version stamp is an expected difference: mask it, by name
        rules = self.tmp / "rules.toml"
        rules.write_text("[compare]\ntemplate_pattern = '[A-Z_]+'\n"
                         "[[mask.xml]]\nname = 'template-version'\nxpath = '/document/@template'\n")
        code, _ = run("compare", str(out3), str(out4), "--out", str(self.tmp / "parity"), "--rules", str(rules))
        self.assertEqual(code, 1)
        report = json.loads((self.tmp / "parity" / "parity.json").read_text())
        changed = {d["document"] for d in report["documents"] if d["issues"]}
        # only the NY record uses the changed block; the Ohio letter is unaffected
        self.assertEqual(changed, {"CLAIM_ACK/C1002.txt", "CLAIM_ACK/C1002.xml"})
        self.assertEqual(list(report["templates"]), ["CLAIM_ACK"])

    def test_csv_records_with_nested_columns(self):
        csv_path = self.tmp / "r.csv"
        csv_path.write_text("id,letter/date,holder/name,policy/number,policy/state,claim/id,claim/received,claim/amount\n"
                            "R1,2026-12-09,Ana,P-1,TX,R1,2026-12-02,99\n", encoding="utf-8")
        code, out = run("compose", str(self.pkg), str(csv_path), "--out", str(self.tmp / "o"), "--formats", "txt")
        self.assertEqual(code, 0, out)
        self.assertIn("$99.00", (self.tmp / "o/CLAIM_ACK/R1.txt").read_text())


class Respond(Base):
    def new(self, record="C1002.xml", actor="alice") -> respond.Case:
        return respond.create(self.tmp / "store", self.pkg, self.records / record, actor)

    def reload(self, case):
        return respond.load(self.tmp / "store", case.id)

    def test_full_review_cycle_and_audit(self):
        case = self.new()
        respond.edit(case, "note", "We expedited this at your request.", "alice")
        self.assertEqual(respond.submit(self.reload(case), "alice"), "submitted")
        case = self.reload(case)
        self.assertEqual(sorted(case.routes), ["compliance", "ny-review"])
        with self.assertRaises(respond.CaseError):
            respond.approve(case, "alice")
        respond.return_case(case, "bob", "shorten the note")
        respond.edit(self.reload(case), "note", "Expedited.", "alice")
        respond.submit(self.reload(case), "alice")
        respond.approve(self.reload(case), "bob")
        outputs = respond.issue(self.reload(case), "bob", self.tmp / "run1")
        self.assertIn("Expedited.", (self.tmp / "run1" / next(k for k in outputs if k.endswith(".txt"))).read_text())
        self.assertEqual(respond.verify(case.dir), [])
        self.assertEqual(self.reload(case).state, "issued")

    def test_locked_and_rules_are_enforced_server_side(self):
        case = self.new("C1001.xml")
        with self.assertRaises(respond.CaseError):
            respond.edit(case, "header", "changed letterhead", "alice")
        with self.assertRaises(engine.AssembleError):
            respond.choose(case, "body", ["ack-missing-docs"], "alice")   # rule: no missing items
        with self.assertRaises(engine.AssembleError):
            respond.edit(case, "note", "x" * 801, "alice")

    def test_no_route_goes_straight_to_approved(self):
        case = self.new("C1001.xml")
        self.assertEqual(respond.submit(case, "alice"), "approved")

    def test_tampering_is_detected(self):
        case = self.new()
        respond.edit(case, "note", "first", "alice")
        respond.edit(self.reload(case), "note", "second", "alice")
        journal = case.dir / "journal.jsonl"
        lines = journal.read_text().splitlines()
        lines[1] = lines[1].replace("first", "FIRST")
        journal.write_text("\n".join(lines) + "\n")
        self.assertTrue(any("chain broken" in p for p in respond.verify(case.dir)))
        with self.assertRaises(respond.CaseError):
            self.reload(case)

    def test_record_change_is_detected(self):
        case = self.new()
        (case.dir / "record.xml").write_text((case.dir / "record.xml").read_text().replace("4200", "42000"))
        self.assertIn("record.xml changed since the case was created", respond.verify(case.dir))

    def test_replay_against_upgraded_package(self):
        case = self.new()
        respond.submit(case, "alice")
        respond.approve(self.reload(case), "bob")
        respond.issue(self.reload(case), "bob", self.tmp / "v3")
        result = respond.replay(self.tmp / "store", self.package_v4(), self.tmp / "v4")
        self.assertEqual(result["replayed"], [case.id])
        self.assertIn("45 days", (self.tmp / "v4" / "CLAIM_ACK" / f"{case.id}.txt").read_text())
        self.assertIn("30 days", (self.tmp / "v3" / "CLAIM_ACK" / f"{case.id}.txt").read_text())

    def test_cli_round_trip(self):
        store = str(self.tmp / "s")
        code, out = run("respond", "new", str(self.pkg), str(self.records / "C1001.xml"), "--store", store,
                        "--actor", "alice")
        self.assertEqual(code, 0)
        cid = json.loads(out)["case"]
        self.assertEqual(run("respond", "edit", cid, "closing", "--text", "x", "--store", store)[0], 2)
        self.assertEqual(run("respond", "submit", cid, "--store", store, "--actor", "alice")[1].strip(), "approved")
        self.assertEqual(run("respond", "issue", cid, "--store", store, "--out", str(self.tmp / "o"))[0], 0)
        self.assertEqual(run("respond", "verify", cid, "--store", store)[0], 0)


if __name__ == "__main__":
    unittest.main()
