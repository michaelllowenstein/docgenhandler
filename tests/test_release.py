"""Entry-point and packaging tests: what a user runs after extracting a release.

These guard against a release where `dgh --help` lacks `flow`, or where make/just cannot run the
guide from a clean export, and check that a half-applied update is detected.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from docgenhandler import flows, release

REPO = Path(__file__).resolve().parent.parent
ENV = dict(os.environ, DGH_NO_JOURNAL="1")


def _run(cmd, cwd, timeout=120):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=ENV, timeout=timeout)


SKIP_DIRS = {".git", ".venv", "venv", "__pycache__", "raw", "corpus", "reports", "runs", "journal", "dist",
             "build", ".pytest_cache"}


def _exported_tree(dest: Path) -> Path:
    """A clean copy of the files in this folder (not git HEAD: a checkout may hold an extracted
    release on top of an older commit). Excludes .git, .venv, caches, journals and raw data."""
    tree = dest / "tree"
    shutil.copytree(REPO, tree, ignore=lambda d, names: [n for n in names if n in SKIP_DIRS or n.endswith(
        (".pyc", ".egg-info", ".zip", ".bundle"))])
    return tree


def _tree_files(tree: Path) -> list[str]:
    out = []
    for d, dirs, files in os.walk(tree):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        out += [(Path(d) / f).relative_to(tree).as_posix() for f in files]
    return out


class EntryPoint(unittest.TestCase):
    def test_help_lists_flow_and_selftest(self):
        r = _run([sys.executable, "-m", "docgenhandler", "--help"], REPO)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("flow", r.stdout)
        self.assertIn("selftest", r.stdout)

    def test_flow_help_through_cli(self):
        r = _run([sys.executable, "-m", "docgenhandler", "flow", "--help"], REPO)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("invalid choice", r.stderr)
        self.assertIn("flow", r.stdout)

    @unittest.skipIf(os.name == "nt", "bin/dgh is the POSIX launcher")
    def test_bin_dgh_flow_list(self):
        # through bash, as make and just call it, so a lost exec bit does not matter
        r = _run(["bash", str(REPO / "bin" / "dgh"), "flow", "list"], REPO)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("open-day", r.stdout)


class Generated(unittest.TestCase):
    def test_makefile_and_justfile_are_current(self):
        self.assertEqual((REPO / "Makefile").read_text(encoding="utf-8"), flows.export_make(),
                         "Makefile is stale: run dgh flow export make --write")
        self.assertEqual((REPO / "justfile").read_text(encoding="utf-8"), flows.export_just(),
                         "justfile is stale: run dgh flow export just --write")


class ExportedTree(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dgh-export-"))
        self.tree = _exported_tree(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    @unittest.skipUnless(shutil.which("make") and os.name != "nt", "needs GNU make on POSIX")
    def test_make_guide_on_export(self):
        r = _run(["make", "guide", "FLOW=open-day"], self.tree)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("open-day", r.stdout)
        r = _run(["make", "guide"], self.tree)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("invalid choice", r.stderr)

    @unittest.skipUnless(shutil.which("just") and os.name != "nt", "needs just on POSIX")
    def test_just_guide_on_export(self):
        r = _run(["just", "guide", "open-day"], self.tree)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("open-day", r.stdout)

    def _manifest(self):
        m = release.build(self.tree, _tree_files(self.tree))
        (self.tree / release.MANIFEST).write_text(json.dumps(m), encoding="utf-8")

    def test_manifest_detects_partial_update(self):
        self._manifest()
        r = release.check(self.tree)
        self.assertEqual((r["missing"], r["differs"], r["edited"]), ([], [], []))
        # simulate an unzip that kept an older commands.py
        cmds = self.tree / "docgenhandler" / "commands.py"
        cmds.write_text(cmds.read_text(encoding="utf-8").replace('"flow"', '"flowx"'), encoding="utf-8")
        r = release.check(self.tree)
        self.assertIn("docgenhandler/commands.py", r["differs"])
        p = _run([sys.executable, "-m", "docgenhandler.release", "--after-failure"], self.tree)
        self.assertEqual(p.returncode, 2)
        self.assertIn("does NOT match", p.stdout)

    def test_edited_engagement_is_reported_not_failed(self):
        self._manifest()
        ws = self.tree / "engagements" / "aaalife" / "workspace.toml"
        ws.write_text(ws.read_text(encoding="utf-8") + "\n# my own edit\n", encoding="utf-8")
        r = release.check(self.tree)
        self.assertEqual((r["missing"], r["differs"]), ([], []))
        self.assertEqual(r["edited"], ["engagements/aaalife/workspace.toml"])
        p = _run([sys.executable, "-m", "docgenhandler.release"], self.tree)
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertIn("engagements/aaalife/workspace.toml", p.stdout)

    def test_suite_ignores_edited_engagement(self):
        """The handler tests read tests/fixtures, so a user's engagement edits cannot fail them."""
        ws = self.tree / "engagements" / "aaalife" / "workspace.toml"
        ws.write_text(ws.read_text(encoding="utf-8").replace('deadline = "2026-12-31"', ""), encoding="utf-8")
        pf = self.tree / "engagements" / "aaalife" / "preflight.toml"
        pf.write_text(pf.read_text(encoding="utf-8").split("[[mask]]")[0], encoding="utf-8")
        p = _run([sys.executable, "-m", "unittest", "tests.test_handler.PreflightEngagement",
                  "tests.test_handler.DiffVerifyMask", "tests.test_handler.ToolsAndWorkspace"], self.tree)
        self.assertEqual(p.returncode, 0, p.stderr[-3000:])

    @unittest.skipUnless(shutil.which("make") and os.name != "nt", "needs GNU make on POSIX")
    def test_lost_exec_bit_is_reported_and_make_still_works(self):
        self._manifest()
        launcher = self.tree / "bin" / "dgh"
        launcher.chmod(0o644)
        self.assertEqual(release.check(self.tree)["noexec"], ["bin/dgh"])
        r = _run(["make", "guide", "FLOW=open-day"], self.tree)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    @unittest.skipIf(os.name == "nt" or os.environ.get("DGH_NESTED_UPDATE"), "POSIX only; not inside itself")
    def test_update_in_place_keeps_engagement_and_fixes_old_code(self):
        import zipfile
        self._manifest()
        rel_zip = self.tmp / "docgenhandler-test.zip"
        with zipfile.ZipFile(rel_zip, "w") as z:
            for f in _tree_files(self.tree):
                z.write(self.tree / f, "docgenhandler/" + f)
        user = self.tmp / "user"
        shutil.copytree(self.tree, user)
        cmds = user / "docgenhandler" / "commands.py"   # an older CLI without `flow`
        cmds.write_text(cmds.read_text(encoding="utf-8").replace('"flow"', '"flowx"'), encoding="utf-8")
        ws = user / "engagements" / "aaalife" / "workspace.toml"
        mine = ws.read_text(encoding="utf-8") + "\n# my own edit\n"
        ws.write_text(mine, encoding="utf-8")
        (user / "bin" / "dgh").chmod(0o644)
        env = dict(ENV, DGH_NESTED_UPDATE="1")
        p = subprocess.run(["bash", str(user / "scripts" / "update-in-place.sh"), str(rel_zip)], cwd=user,
                           capture_output=True, text=True, env=env, timeout=600)
        self.assertEqual(p.returncode, 0, p.stdout[-3000:] + p.stderr[-3000:])
        self.assertIn("1 file(s) updated", p.stdout)
        self.assertIn("engagements/aaalife/workspace.toml", p.stdout)
        self.assertEqual(ws.read_text(encoding="utf-8"), mine)          # engagement edit kept
        self.assertIn('"flow"', cmds.read_text(encoding="utf-8"))       # code replaced
        self.assertTrue(os.access(user / "bin" / "dgh", os.X_OK))
        self.assertTrue(list((user / ".dgh-backup").glob("*.tgz")))

    def test_manifest_matches_crlf_checkout(self):
        self._manifest()
        f = self.tree / "docgenhandler" / "flows.py"
        f.write_bytes(f.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(release.check(self.tree)["differs"], [])


class ManifestBuild(unittest.TestCase):
    def test_build_covers_code_not_data(self):
        m = release.build(REPO, _tree_files(REPO))
        self.assertIn("docgenhandler/commands.py", m["files"])
        self.assertIn("Makefile", m["files"])
        self.assertFalse([f for f in m["files"] if f.startswith(("engagements/", "samples/", "runbooks/"))])
        self.assertIn("engagements/aaalife/workspace.toml", m["defaults"])
        self.assertFalse([f for f in m["defaults"] if "/samples/raw/" in f or "/journal/" in f])
        json.dumps(m)


if __name__ == "__main__":
    unittest.main()
