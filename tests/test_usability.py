"""1.1.7: clear errors for common mistakes, the rehearsal gate exit code, and the make-mock data set."""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from docgenhandler import cli, gate, preflight, workspace

ROOT = Path(__file__).resolve().parent.parent


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main([str(a) for a in argv])
    return rc, out.getvalue(), err.getvalue()


class Mock(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="dgh-mock-"))
        cls.mock = cls.tmp / "mock"
        p = subprocess.run([sys.executable, str(ROOT / "tools" / "make-mock.py"), str(cls.mock)],
                           capture_output=True, text=True)
        assert p.returncode == 0, p.stdout + p.stderr

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, True)

    def setUp(self):
        self._env = {k: os.environ.get(k) for k in ("DGH_WORKSPACE", "DGH_NO_JOURNAL")}
        os.environ["DGH_NO_JOURNAL"] = "1"

    def tearDown(self):
        for k, v in self._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def test_mock_records_pass_the_engagement_preflight(self):
        cfg = preflight.load_config(ROOT / "engagements" / "aaalife" / "preflight.toml")
        res = preflight.validate_paths([self.mock / "xml"], cfg)
        self.assertEqual(len(res), 12)
        self.assertTrue(all(not [f for f in r.findings if f.level == "error"] for r in res))

    def test_broken_mock_records_fail_for_the_intended_reasons(self):
        cfg = preflight.load_config(ROOT / "engagements" / "aaalife" / "preflight.toml")
        codes = {f.code for r in preflight.validate_paths([self.mock / "xml-broken"], cfg) for f in r.findings}
        self.assertIn("XP001", codes)   # malformed
        self.assertIn("XP014", codes)   # 63-digit scanline

    def test_mock_has_no_sample_identities(self):
        sample = (ROOT / "engagements" / "aaalife" / "samples" / "T001_policy.masked.xml").read_text(encoding="utf-8")
        for f in (self.mock / "xml").glob("*.xml"):
            text = f.read_text(encoding="utf-8")
            for value in ("1316687755", "Riley Johnson"):
                if value in sample:
                    self.assertNotIn(value, text, f.name)

    def test_xml_validate_accepts_a_folder(self):
        rc, out, _ = run("xml", "validate", self.mock / "xml")
        self.assertEqual(rc, 0)
        self.assertIn('"files": 12', out)

    def test_pf_words_on_postscript_says_convert_first(self):
        rc, _, err = run("pf", "words", self.mock / "corpus" / "baseline" / "T001" / "T001_letter.ps")
        self.assertEqual(rc, 2)
        self.assertIn("not a PDF", err)

    def test_data_synth_on_a_folder_says_one_file(self):
        rc, _, err = run("data", "synth", self.mock / "xml", "--out", self.tmp / "s")
        self.assertEqual(rc, 2)
        self.assertIn("ONE sample", err)

    def test_reconcile_without_folders_is_an_error_not_an_empty_pass(self):
        rc, _, err = run("ops", "reconcile")
        self.assertEqual(rc, 2)
        self.assertIn("--input", err)

    def test_sync_without_zip_names_the_argument(self):
        rc, _, err = run("sync", "apply")
        self.assertEqual(rc, 2)
        self.assertIn("needs the bundle", err)

    def test_normalize_names_the_wrong_input(self):
        rc, _, err = run("normalize", self.mock / "xml" / "PR_001.xml", self.tmp / "n.xml")
        self.assertEqual(rc, 2)
        self.assertIn("pf normalize", err)
        rc, _, _ = run("normalize", self.mock / "records" / "PR_001.json", self.tmp / "n.xml")
        self.assertEqual(rc, 0)

    def test_rehearsal_gate_never_reports_a_tool_error_for_injected_mutations(self):
        ws_dir = self.tmp / "ws-gate"
        workspace.init(ws_dir, "Gate", "2026-12-31", 10)
        s = gate.run(workspace.load(ws_dir),
                     count=6, seed=1, inject_count=5,
                     sample=ROOT / "engagements" / "aaalife" / "samples" / "T001_policy.masked.xml",
                     out=self.tmp / "gate", log=lambda *_: None)
        self.assertLessEqual(s["worst"], 1)


if __name__ == "__main__":
    unittest.main()
