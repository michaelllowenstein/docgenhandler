"""Tests for the docgenhandler additions: pre-flight (xpkit), data prep, mapping, migration path,
Jira, matrix, journal and dashboard, sync, ops, tools and the rehearsal gate.

Run from the repo root:  python -m unittest discover -s tests -t .
Every test works in a temporary directory and never writes to engagements/.
"""
from __future__ import annotations

import csv
import datetime as dt
import io
import json
import os
import shutil
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from lxml import etree

from docgenhandler import (cli, dashboard, jira, mapping, matrix, migrate, ops, preflight, progress, sync,
                           testdata, toolbox, workspace)

ROOT = Path(__file__).resolve().parent.parent
XP = ROOT / "examples" / "xpkit"
XP_CFG = XP / "xpkit.config.json"
# a frozen copy of the shipped engagement: the live engagements/aaalife is yours to edit
ENG = ROOT / "tests" / "fixtures" / "aaalife"
LIVE_ENG = ROOT / "engagements" / "aaalife"
SAMPLE = ENG / "samples" / "T001_policy.masked.xml"


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main([str(a) for a in argv])
    return rc, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dgh-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.ws_dir = self.tmp / "ws"
        workspace.init(self.ws_dir, "Test engagement", "2026-12-31", 10)
        self._env = {k: os.environ.get(k) for k in ("DGH_WORKSPACE", "DGH_MASK_SALT", "DGH_NO_JOURNAL")}
        os.environ["DGH_WORKSPACE"] = str(self.ws_dir)
        os.environ["DGH_MASK_SALT"] = "unit-test-salt"
        os.environ.pop("DGH_NO_JOURNAL", None)
        self.addCleanup(self._restore)
        self.ws = workspace.load(self.ws_dir)

    def _restore(self):
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def codes(self, results) -> set[str]:
        return {f.code for r in results for f in r.findings}


# --------------------------------------------------------------------------- pre-flight (xpkit parity)

class PreflightValidate(Base):
    def setUp(self):
        super().setUp()
        self.cfg = preflight.load_config(XP_CFG)

    def test_good_file_passes(self):
        res = preflight.validate_paths([XP / "inputs" / "policies_good.xml"], self.cfg)
        self.assertEqual([f.code for f in res[0].findings if f.level == "error"], [])

    def test_bad_file_matches_xpkit_quickstart(self):
        res = preflight.validate_paths([XP / "inputs" / "policies_bad.xml"], self.cfg)
        errors = [f for f in res[0].findings if f.level == "error"]
        warnings = [f for f in res[0].findings if f.level == "warning"]
        self.assertEqual((len(errors), len(warnings)), (7, 2))
        self.assertTrue({"XP002", "XP004", "XP010", "XP013", "XP016", "XP020", "XP021"} <= self.codes(res))

    def test_control_character_is_found_and_named(self):
        res = preflight.validate_paths([XP / "inputs_broken" / "policies_ctrlchar.xml"], self.cfg)
        self.assertIn("XP001", self.codes(res))

    def test_cli_exit_codes_and_reports(self):
        rep = self.tmp / "rep"
        rc, out, _ = run("pf", "validate", "-c", XP_CFG, "-r", rep, XP / "inputs" / "policies_good.xml")
        self.assertEqual(rc, 0, out)
        rc, _, _ = run("pf", "validate", "-c", XP_CFG, XP / "inputs" / "policies_bad.xml")
        self.assertEqual(rc, 1)
        self.assertTrue(any(rep.glob("*.json")) and any(rep.glob("*.xml")) and any(rep.glob("*.html")))

    def test_explain_knows_every_code(self):
        for code in ("XP001", "XP010", "XP014", "VF003", "VF006"):
            self.assertNotIn("unknown", preflight.explain(code).lower(), code)


class PreflightEngagement(Base):
    """The AAA Life sample against the engagement config: the one real finding is the Scanline length."""

    def test_masked_sample_only_fails_on_scanline_length(self):
        cfg = preflight.load_config(ENG / "preflight.toml")
        res = preflight.validate_paths([SAMPLE], cfg)
        self.assertEqual({f.code for f in res[0].findings if f.level == "error"}, {"XP014"})
        self.assertIn("Scanline", res[0].findings[0].message)


class ProfileAndXsd(Base):
    def test_inferred_xsd_accepts_its_own_sample_and_empty_repeats(self):
        doc = (b"<R><Items><Item><A>1</A><B>x</B></Item><Item><A>2</A></Item><Item/></Items>"
               b"<Extras><Extra><G>1</G></Extra><Extra/></Extras></R>")
        f = self.tmp / "s.xml"
        f.write_bytes(doc)
        prof = preflight.profile([f])
        xsd = etree.XMLSchema(etree.fromstring(preflight.infer_xsd(prof).encode()))
        self.assertTrue(xsd.validate(etree.parse(str(f))), xsd.error_log)
        # one item is enough for a document whose sample had three
        self.assertTrue(xsd.validate(etree.fromstring(b"<R><Items><Item><A>1</A></Item></Items><Extras><Extra/></Extras></R>")))

    def test_engagement_xsd_accepts_masked_sample(self):
        xsd = etree.XMLSchema(etree.parse(str(ENG / "schemas" / "print_request.inferred.xsd")))
        self.assertTrue(xsd.validate(etree.parse(str(SAMPLE))), xsd.error_log)

    def test_profile_diff_reports_new_and_missing_paths(self):
        a, b = self.tmp / "a.xml", self.tmp / "b.xml"
        a.write_text("<R><X>1</X><Y>2</Y></R>")
        b.write_text("<R><X>1</X><Z>3</Z></R>")
        diff = preflight.profile_diff(preflight.profile([a]), preflight.profile([b]))
        text = json.dumps(diff)
        self.assertIn("/R/Y", text)
        self.assertIn("/R/Z", text)


class DiffVerifyMask(Base):
    def setUp(self):
        super().setUp()
        self.cfg = preflight.load_config(XP_CFG)

    def test_semantic_diff_ignores_volatile_fields(self):
        a = XP / "outputs" / "v46" / "POL-1001_J20261201083000.xml"
        b = XP / "outputs" / "v234" / "POL-1001_J20261201091500.xml"
        with_cfg = preflight.diff_files(a, b, self.cfg)
        without = preflight.diff_files(a, b, {})
        self.assertGreater(len(without), len(with_cfg))
        self.assertEqual([d["path"] for d in with_cfg], ["/DocumentIndex/Document/Mailing/Zip"])

    def test_verify_finds_zip_page_and_font_drift(self):
        res = preflight.verify_dirs(XP / "outputs" / "v46", XP / "outputs" / "v234", self.cfg)
        codes = self.codes(res)
        self.assertIn("VF003", codes)
        self.assertIn("VF004", codes)

    def test_mask_is_deterministic_and_removes_the_value(self):
        cfg = preflight.load_config(ENG / "preflight.toml")
        src = self.tmp / "in.xml"
        src.write_text("<Print_Requests><Print_Request><Header><Policy_Number>1234567890</Policy_Number></Header>"
                       "<Insured><First_Name>Jane</First_Name><Last_Name>Doe</Last_Name></Insured>"
                       "</Print_Request></Print_Requests>")
        a, b = self.tmp / "a.xml", self.tmp / "b.xml"
        preflight.mask_file(src, a, cfg, "salt-one-1")
        preflight.mask_file(src, b, cfg, "salt-one-1")
        self.assertEqual(a.read_bytes(), b.read_bytes())
        self.assertNotIn(b"Jane", a.read_bytes())
        self.assertNotIn(b"1234567890", a.read_bytes())
        c = self.tmp / "c.xml"
        preflight.mask_file(src, c, cfg, "salt-two-2")
        self.assertNotEqual(a.read_bytes(), c.read_bytes())

    def test_normalize_strips_bom_and_reports_it(self):
        out, changes = preflight.normalize_bytes(b"\xef\xbb\xbf<a>1</a>\r\n")
        self.assertFalse(out.startswith(b"\xef\xbb\xbf"))
        self.assertIn("removed BOM", changes)

    def test_manifest_detects_tamper(self):
        d = self.tmp / "out"
        d.mkdir()
        (d / "a.txt").write_text("one")
        m = preflight.manifest_create(d)
        self.assertEqual(preflight.manifest_check(d, m), [])
        (d / "a.txt").write_text("two")
        self.assertTrue(preflight.manifest_check(d, m))


# --------------------------------------------------------------------------- data prep

class TestData(Base):
    def test_synth_is_deterministic_and_has_no_sample_identity(self):
        a, b = self.tmp / "a", self.tmp / "b"
        testdata.synth(SAMPLE, a, 4, seed=3)
        testdata.synth(SAMPLE, b, 4, seed=3)
        fa = sorted(p.relative_to(a) for p in a.rglob("*.xml"))
        self.assertEqual(len(fa), 4)
        for rel in fa[1:]:  # T001 is the masked sample itself
            self.assertEqual((a / rel).read_bytes(), (b / rel).read_bytes())
        sample_policy = etree.parse(str(SAMPLE)).findtext(".//Header/Policy_Number")
        other = etree.parse(str(a / fa[1])).findtext(".//Header/Policy_Number")
        self.assertNotEqual(sample_policy, other)

    def test_inject_writes_register_outside_corpus_and_protects_t001(self):
        a = self.tmp / "corpus"
        testdata.synth(SAMPLE, a, 6, seed=1)
        out = self.tmp / "inj"
        rep = testdata.inject(a, out, 4, seed=2)
        self.assertEqual(rep["mutated"], 4)
        reg = Path(rep["register"])
        self.assertFalse(str(reg).startswith(str(out) + os.sep))
        rows = list(csv.DictReader(reg.open(encoding="utf-8")))
        self.assertTrue(rows and all(r.get("found_in") == "rehearsal" for r in rows), rows[:1])
        self.assertNotIn("T001", {r.get("template_id") for r in rows})

    def test_lab_round_and_score(self):
        root = self.tmp / "lab"
        rc, out, err = run("data", "lab-round", root, "--count", "12", "--seed", "1")
        self.assertIn(rc, (0, 1), err)
        log = json.loads((root / "answers" / "mutation_log.json").read_text())
        diag = self.tmp / "diag.csv"
        with diag.open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "category"])
            for m in log["mutated"]:
                w.writerow([m["id"], m["category"]])
        s = testdata.score(root / "answers" / "mutation_log.json", diag)
        self.assertEqual(s["accuracy"], 1.0)


# --------------------------------------------------------------------------- mapping

class Mapping(Base):
    def test_scaffold_identity_round_trips_the_sample(self):
        spec_p = self.tmp / "spec.csv"
        mapping.scaffold(SAMPLE, spec_p)
        spec = mapping.read_spec(spec_p)
        self.assertTrue(any("[]" in r["source"] for r in spec))
        tree, issues = mapping.apply(spec, etree.parse(str(SAMPLE)))
        self.assertEqual(issues, [])
        out = self.tmp / "out.xml"
        tree.write(str(out))
        self.assertEqual(preflight.diff_files(SAMPLE, out, {}), [])

    def test_repeating_group_keeps_alignment_when_a_field_is_absent(self):
        src = etree.fromstring(b"<R><T><Row><A>1</A><B>x</B></Row><Row><A>2</A></Row><Row><A>3</A><B>z</B></Row></T></R>")
        spec = [{"source": "/R/T/Row[]/B", "target": "/D/Rows/Item[]/b", "transform": "", "required": ""},
                {"source": "/R/T/Row[]/A", "target": "/D/Rows/Item[]/a", "transform": "", "required": ""}]
        tree, issues = mapping.apply(spec, etree.ElementTree(src))
        items = tree.getroot().findall("Rows/Item")
        self.assertEqual([(i.findtext("a"), i.findtext("b")) for i in items], [("1", "x"), ("2", None), ("3", "z")])
        self.assertEqual(issues, [])

    def test_transforms(self):
        t = mapping.apply_transform
        self.assertEqual(t(" 12.345 ", "trim|money:2")[0], "12.35")
        self.assertEqual(t("12/01/2026", "date:%m/%d/%Y>%Y-%m-%d")[0], "2026-12-01")
        self.assertEqual(t("A", "map:A=Alpha;B=Beta")[0], "Alpha")
        self.assertEqual(t("x" * 60, "maxlen:50")[1], ["length 60 > 50"])
        self.assertEqual(t(None, "default:N/A")[0], "N/A")
        with self.assertRaises(ValueError):
            t("x", "nonsense")


# --------------------------------------------------------------------------- migration path, Jira, matrix

class MigrationPath(Base):
    def test_business_days_skip_weekends(self):
        days = migrate.business_days(dt.date(2026, 12, 11), dt.date(2026, 12, 15))
        self.assertEqual([d.isoformat() for d in days], ["2026-12-11", "2026-12-14", "2026-12-15"])

    def test_plan_fits_before_reserve(self):
        doclist = ENG / "samples" / "likely_active_docs.csv"
        p = migrate.plan(doclist, dt.date(2026, 12, 31), today=dt.date(2026, 12, 14), reserve_days=3)
        out = self.tmp / "plan"
        migrate.write(p, out)
        rows = list(csv.DictReader((out / "migration_path.csv").open(encoding="utf-8")))
        self.assertTrue(rows)
        last_work = migrate.business_days(dt.date(2026, 12, 14), dt.date(2026, 12, 31))[-4]
        planned = [r for r in rows if r.get("planned_date")]
        self.assertTrue(planned)
        self.assertTrue(all(r["planned_date"] <= last_work.isoformat() for r in planned))


class Jira(Base):
    def write_csv(self) -> Path:
        p = self.tmp / "jira.csv"
        p.write_text(
            "key,summary,status,type,assignee,parent,due,priority\n"
            "CORE-1,Gate one,In Progress,Story,Ann,,01/Dec/26,High\n"
            "CORE-2,Defect A,Open,Bug,Unassigned,CORE-9,,High\n"
            "CORE-3,Defect B,Open,Bug,Bo,CORE-9,,Medium\n"
            "CORE-4,Done thing,Done,Task,Ann,,,Low\n", encoding="utf-8")
        return p

    def test_summary_finds_overdue_unassigned_and_clusters(self):
        s = jira.summarize(jira.read([self.write_csv()]), today=dt.date(2026, 12, 12))
        self.assertEqual([o["key"] for o in s["overdue"]], ["CORE-1"])
        self.assertIn("CORE-2", s["unassigned_open"])
        self.assertIn("CORE-9", json.dumps(s["defect_clusters"]))

    def test_engagement_exports_parse(self):
        rows = jira.read(sorted((ENG / "jira").glob("*.csv")))
        self.assertGreater(len(rows), 50)
        self.assertTrue(all(r["key"].startswith("CORE-") for r in rows))


class Matrix(Base):
    def test_status_rules(self):
        p = self.ws.require("matrix")
        r = matrix.add(p, {"template_id": "T1", "workflow": "batch", "environment": "DEV"})
        with self.assertRaises(ValueError):
            matrix.update(p, r["case_id"], {"status": "PASS"})
        with self.assertRaises(ValueError):
            matrix.update(p, r["case_id"], {"status": "FAIL"})
        matrix.update(p, r["case_id"], {"status": "FAIL", "defect_id": "CORE-731", "evidence_reference": "e"})
        row = matrix.update(p, r["case_id"], {"status": "PASS", "baseline_reference": "legacy/T1.pdf",
                                              "evidence_reference": "e"})
        self.assertEqual(row["status"], "PASS")
        self.assertTrue(row["executed_at_with_timezone"])
        self.assertEqual(matrix.check(matrix.read(p)), [])

    def test_rehearsal_rows_are_rejected(self):
        p = self.ws.require("matrix")
        rows = matrix.read(p) + [dict({c: "" for c in matrix.COLS}, case_id="C9", template_id="T9",
                                      status="FAIL", defect_id="RH-1", evidence_reference="x",
                                      source_system="rehearsal")]
        self.assertTrue(matrix.check(rows))

    def test_cli_add_set_coverage(self):
        rc, out, err = run("matrix", "add", "--template", "T1", "--workflow", "batch")
        self.assertEqual(rc, 0, err)
        rc, out, err = run("matrix", "set", "C0001", "blocked", "--actual", "no baseline")
        self.assertEqual(rc, 0, err)
        cov = matrix.coverage(matrix.read(self.ws.require("matrix")), 10)
        self.assertEqual(cov["templates_by_state"]["BLOCKED"], 1)


# --------------------------------------------------------------------------- journal, snapshot, dashboard

class Journal(Base):
    def test_snapshot_is_idempotent_and_delta_moves(self):
        p = self.ws.require("matrix")
        progress.snapshot(self.ws, dt.date(2026, 12, 11))
        r = matrix.add(p, {"template_id": "T1", "workflow": "batch"})
        matrix.update(p, r["case_id"], {"status": "PASS", "baseline_reference": "b", "evidence_reference": "e"})
        progress.snapshot(self.ws, dt.date(2026, 12, 12))
        progress.snapshot(self.ws, dt.date(2026, 12, 12))
        snaps = progress.snapshots(self.ws)
        self.assertEqual([s["date"] for s in snaps], ["2026-12-11", "2026-12-12"])
        self.assertEqual(progress.delta(self.ws, dt.date(2026, 12, 12))["delta"]["templates_passed"], 1)

    def test_rehearsal_defects_never_count_as_client_defects(self):
        d = self.ws_dir / "tracker" / "defects.csv"
        d.write_text("id,templates,status,severity,found_in,root_cause\n"
                     "D-1,T1,open,high,DEV,mapping\nRH-1,T2,open,high,rehearsal,injected\n", encoding="utf-8")
        ids = [r["id"] for r in progress.client_defects(self.ws)]
        self.assertEqual(ids, ["D-1"])

    def test_commands_write_the_journal_and_standup_groups_repeats(self):
        run("log", "first note")
        run("log", "--kind", "blocker", "waiting on DBA", "--ref", "CORE-709")
        for _ in range(3):
            run("pf", "validate", "-c", XP_CFG, XP / "inputs" / "policies_good.xml")
        text = progress.standup(self.ws)
        self.assertIn("waiting on DBA (CORE-709)", text)
        self.assertIn("(x3)", text)

    def test_no_journal_switch(self):
        os.environ["DGH_NO_JOURNAL"] = "1"
        run("pf", "validate", "-c", XP_CFG, XP / "inputs" / "policies_good.xml")
        self.assertEqual(progress.events(self.ws), [])

    def test_dashboard_renders_plain_ascii(self):
        progress.snapshot(self.ws, dt.date(2026, 12, 12))
        text = dashboard.render(self.ws, color=False, ascii_only=True, width=90, today=dt.date(2026, 12, 12))
        self.assertIn("templates passing", text)
        self.assertNotIn("\x1b[", text)
        text.encode("ascii")

    def test_today_command_runs(self):
        rc, out, err = run("today", "--no-color")
        self.assertEqual(rc, 0, err)
        self.assertIn("Standup", out)


# --------------------------------------------------------------------------- sync

class Sync(Base):
    def make_repo(self) -> Path:
        repo = self.tmp / "repo"
        (repo / "pkg").mkdir(parents=True)
        (repo / "pkg" / "a.py").write_text("print(1)\n")
        (repo / "e" / "journal").mkdir(parents=True)
        (repo / "e" / "journal" / "events.jsonl").write_text('{"ts":"1","text":"laptop"}\n')
        (repo / "e" / "samples" / "raw").mkdir(parents=True)
        (repo / "e" / "samples" / "raw" / "real.xml").write_text("<secret/>")
        (repo / "e" / "reports").mkdir()
        (repo / "e" / "reports" / "big.html").write_text("x")
        return repo

    def test_pack_excludes_raw_data_and_reports(self):
        repo = self.make_repo()
        z = self.tmp / "s.zip"
        sync.pack(repo, z)
        names = zipfile.ZipFile(z).namelist()
        self.assertIn("pkg/a.py", names)
        self.assertFalse(any("raw/" in n or "reports/" in n for n in names), names)
        self.assertEqual(sync.verify(z), [])

    def test_tamper_is_detected(self):
        repo = self.make_repo()
        z = self.tmp / "s.zip"
        sync.pack(repo, z)
        bad = self.tmp / "bad.zip"
        with zipfile.ZipFile(z) as src, zipfile.ZipFile(bad, "w") as dst:
            for n in src.namelist():
                data = src.read(n)
                dst.writestr(n, data + b"#" if n == "pkg/a.py" else data)
        self.assertTrue(any("pkg/a.py" in p for p in sync.verify(bad)))

    def test_apply_merges_journals_instead_of_overwriting(self):
        repo = self.make_repo()
        z = self.tmp / "s.zip"
        sync.pack(repo, z)
        dest = self.tmp / "jumpbox"
        (dest / "e" / "journal").mkdir(parents=True)
        (dest / "e" / "journal" / "events.jsonl").write_text('{"ts":"0","text":"jumpbox"}\n')
        sync.apply(z, dest)
        text = (dest / "e" / "journal" / "events.jsonl").read_text()
        self.assertIn("laptop", text)
        self.assertIn("jumpbox", text)
        self.assertEqual((dest / "pkg" / "a.py").read_text(), "print(1)\n")


# --------------------------------------------------------------------------- ops, tools, workspace, gate

class Ops(Base):
    def test_logscan_signatures(self):
        log = self.tmp / "messages.log"
        log.write_text("[12/10/26 09:14:01:123 EST] 0000004a x E CWNEN1000E: JNDI failed\n"
                       "[12/10/26 09:15:00:000 EST] 0000004b SQL W String or binary data would be truncated\n"
                       "[12/10/26 09:16:00:000 EST] 0000004b I fine\n")
        rep = ops.logscan([log])
        self.assertIn("CWNEN1000E", rep["counts"])
        self.assertIn("SQL_truncation", rep["counts"])

    def test_reconcile_states(self):
        dirs = {k: self.tmp / k for k in ("in", "arc", "out")}
        for d in dirs.values():
            d.mkdir()
        (dirs["in"] / "P1.xml").write_text("x")
        (dirs["arc"] / "P2.xml").write_text("x")
        (dirs["out"] / "P2.pdf").write_text("x")
        (dirs["arc"] / "P3.xml").write_text("x")
        rep = ops.reconcile(dirs["in"], dirs["arc"], dirs["out"])
        self.assertEqual(rep["summary"], {"waiting": 1, "complete": 1, "archived_no_output": 1})


class ToolsAndWorkspace(Base):
    def test_shipped_tools_describe_themselves(self):
        names = {t["name"] for t in toolbox.tools()}
        self.assertTrue({"xml-peek", "letter-codes", "env-reach", "pull-day-logs"} <= names)
        for t in toolbox.tools():
            self.assertTrue(t["description"] and t["usage"], t["name"])

    def test_xml_peek_runs(self):
        self.assertEqual(toolbox.run("xml-peek", [str(SAMPLE), "--count", "1"]), 0)

    def test_live_engagement_still_loads(self):
        """Your edited engagement must still parse; its values are yours, so they are not asserted."""
        ws = workspace.load(LIVE_ENG)
        preflight.load_config(ws.path("preflight"))

    def test_engagement_workspace_resolves(self):
        ws = workspace.load(ENG)
        self.assertEqual(ws.deadline, dt.date(2026, 12, 31))
        for key in ("preflight", "xsd", "mapping", "matrix", "doclist"):
            self.assertTrue(ws.path(key) and ws.path(key).exists(), key)
        self.assertEqual([g.key for g in ws.gates][:2], ["CORE-588", "CORE-709"])


class Gate(Base):
    def test_rehearsal_gate_runs_every_stage(self):
        for name in ("rules.toml", "preflight.toml"):
            shutil.copy(ENG / name, self.ws_dir / name)
        (self.ws_dir / "schemas").mkdir()
        shutil.copy(ENG / "schemas" / "print_request.inferred.xsd", self.ws_dir / "schemas")
        toml = (self.ws_dir / "workspace.toml").read_text()
        (self.ws_dir / "workspace.toml").write_text(toml)
        from docgenhandler import gate
        ws = workspace.load(self.ws_dir)
        s = gate.run(ws, count=4, seed=1, inject_count=2, sample=SAMPLE, out=self.tmp / "g", log=lambda *_: None)
        self.assertEqual(set(s["stages"]), {"doctor", "corpus", "preflight", "compare", "tracker", "defects"})
        self.assertTrue((self.tmp / "g" / "summary.json").exists())


class CommandConveniences(Base):
    def test_mask_single_file_to_named_output(self):
        out = self.tmp / "x" / "one.masked.xml"
        rc, _, err = run("pf", "mask", SAMPLE, "-o", out)
        self.assertEqual(rc, 0, err)
        self.assertTrue(out.is_file())

    def test_tools_new_writes_description(self):
        root = self.tmp / "tools"
        p = toolbox.new("t-one", "py", "first", root)
        self.assertIn("@description: first", p.read_text())

    def test_audit_skip_accepts_globs(self):
        from docgenhandler.audit import config as acfg, runner
        cfg = acfg.load(ENG / "audit" / "dev.toml")
        kept = runner.select(cfg, skip=["sql-*"])
        self.assertFalse(any(c.id.startswith("sql-") for c in kept))
        self.assertLess(len(kept), len(cfg.checks))

    def test_today_save_writes_standup(self):
        rc, out, err = run("today", "--no-color", "--save")
        self.assertEqual(rc, 0, err)
        self.assertTrue(list((self.ws_dir / "reports").glob("standup-*.md")))


class Flows(Base):
    def test_folder_scans_skip_raw_unless_named(self):
        d = self.tmp / "samples"
        (d / "raw").mkdir(parents=True)
        (d / "a.masked.xml").write_text("<a/>")
        (d / "raw" / "real.xml").write_text("<a/>")
        self.assertEqual([p.name for p in preflight.xml_files([d])], ["a.masked.xml"])
        self.assertEqual([p.name for p in preflight.xml_files([d / "raw"])], ["real.xml"])

    def test_every_flow_resolves_with_examples_and_dry_runs(self):
        from docgenhandler import flows
        for f in flows.FLOWS:
            given = {p.name: p.example or "x" for p in f.params if p.default is None}
            text = flows.capture(f.name, given, self.ws)
            self.assertIn(f"{f.name} done", text, f.name)
            self.assertNotIn("{", text.replace("{{", ""), f.name)  # every placeholder filled

    def test_missing_required_parameter_explains_usage(self):
        from docgenhandler import flows
        with self.assertRaises(ValueError) as cm:
            flows.resolve(flows.BY_NAME["case"], {}, self.ws)
        self.assertIn("make case", str(cm.exception))
        self.assertIn("just case", str(cm.exception))

    def test_flow_runs_and_records(self):
        rc, out, err = run("flow", "case", "TEMPLATE=T9", "WORKFLOW=batch", "SCENARIO=two words")
        self.assertEqual(rc, 0, out + err)
        self.assertEqual(matrix.read(self.ws.require("matrix"))[0]["scenario"], "two words")

    def test_generated_make_and_just_files_are_current(self):
        from docgenhandler import flows
        self.assertEqual((ROOT / "Makefile").read_text(encoding="utf-8"), flows.export_make())
        self.assertEqual((ROOT / "justfile").read_text(encoding="utf-8"), flows.export_just())

    def test_guide_covers_every_flow_and_command(self):
        from docgenhandler import flows
        text = flows.guide(self.ws)
        for f in flows.FLOWS:
            self.assertIn(f"{f.name}  (", text)
        self.assertIn("UNDERLYING DGH COMMANDS", text)


if __name__ == "__main__":
    unittest.main()


class BareCommand(unittest.TestCase):
    def test_no_command_prints_help_and_hint(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main([])
        self.assertEqual(rc, 2)
        self.assertIn("usage: dgh", out.getvalue())
        self.assertIn("no command given", err.getvalue())
        self.assertNotIn("required: cmd", err.getvalue())
