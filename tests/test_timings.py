"""dgh timings: read-only per-job / per-document timings and slow-vs-fast comparison (synthetic data only)."""
from __future__ import annotations

import datetime as dt
import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from docgenhandler import cli, timings # pyright: ignore[reportAttributeAccessIssue]

T0 = dt.datetime(2026, 12, 13, 13, 0, 0)


def _liberty(t: dt.datetime) -> str:
    return f"[{t:%m/%d/%y}, {t:%H:%M:%S}:000 CST]"


def write_log(path: Path, slow_template: str | None = None, gap: int = 1, job_offsets=(("J100", 0), ("J200", 3600))):
    lines = []
    for job, off in job_offsets:
        t = T0 + dt.timedelta(seconds=off)
        for i in range(10):
            tpl = "T014" if i % 2 else "T001"
            dur = 9 if (job == "J200" and slow_template == tpl) else 2
            lines.append(f"{_liberty(t)} I jobId={job} documentId=D{i} template={tpl} started")
            t += dt.timedelta(seconds=dur)
            lines.append(f"{_liberty(t)} I jobId={job} documentId=D{i} template={tpl} completed")
            t += dt.timedelta(seconds=gap if job == "J100" else (gap if slow_template else gap * 8))
        lines.append(f"{_liberty(t)} W unrelated line without ids")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


class Timings(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dgh-timings-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self._env = os.environ.get("DGH_NO_JOURNAL")
        os.environ["DGH_NO_JOURNAL"] = "1"
        self.addCleanup(lambda: os.environ.pop("DGH_NO_JOURNAL", None) if self._env is None else None)

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli.main([str(a) for a in argv])
        return rc, out.getvalue(), err.getvalue()

    def test_timestamp_formats(self):
        self.assertEqual(timings.parse_ts("[12/13/26, 14:05:01:123 CST] x"), dt.datetime(2026, 12, 13, 14, 5, 1, 123000))
        self.assertEqual(timings.parse_ts("[12/13/26 14:05:01:123 CST] x"), dt.datetime(2026, 12, 13, 14, 5, 1, 123000))
        self.assertEqual(timings.parse_ts("2026-12-13 14:05:01,5 INFO"), dt.datetime(2026, 12, 13, 14, 5, 1, 500000))
        self.assertEqual(timings.parse_ts("2026-12-13T14:05:01.250Z"), dt.datetime(2026, 12, 13, 14, 5, 1, 250000))
        self.assertIsNone(timings.parse_ts("no time here"))

    def test_logs_single_template_and_deploy_overlap(self):
        log = self.tmp / "batch.log"
        write_log(log, slow_template="T014")
        dep = self.tmp / "deploys.csv"
        dep.write_text("start,end,label\n2026-12-13T14:00:30,2026-12-13T14:05:00,publish T014 v7\n", encoding="utf-8")
        ev, stats = timings.load([str(log)])
        self.assertEqual(stats["source"], "logs")
        docs = timings.documents(ev)
        js = timings.jobs(ev, docs, timings.load_deploys(str(dep)))
        self.assertEqual([(j.job, j.docs) for j in js], [("J100", 10), ("J200", 10)])
        self.assertEqual(js[1].overlaps, ["publish T014 v7"])
        c = timings.compare(js, "J200", "J100")
        self.assertEqual(c["templates"]["T014"]["ratio"], 4.5)
        self.assertTrue(any(h.startswith("H1") for h in c["hints"]))
        self.assertTrue(any(h.startswith("H5 single template: T014") for h in c["hints"]))

    def test_waiting_between_documents_hint(self):
        log = self.tmp / "batch.log"
        write_log(log, slow_template=None, gap=1)
        ev, _ = timings.load([str(log)])
        js = timings.jobs(ev, timings.documents(ev))
        c = timings.compare(js, "J200", "J100")
        self.assertEqual(c["metrics"]["p50_s"]["ratio"], 1.0)
        self.assertTrue(any("waits between them" in h for h in c["hints"]), c["hints"])

    def test_csv_job_history_with_spaced_headers(self):
        f = self.tmp / "history.csv"
        f.write_text("Job ID,Document ID,Template,Start Time,End Time\n"
                     "J1,D1,T001,2026-12-13 13:00:00,2026-12-13 13:00:02\n"
                     "J1,D2,T001,2026-12-13 13:00:03,2026-12-13 13:00:06\n", encoding="utf-8")
        ev, stats = timings.load([str(f)])
        js = timings.jobs(ev, timings.documents(ev))
        self.assertEqual((stats["source"], js[0].docs, js[0].wall_s, js[0].max_s), ("csv", 2, 6.0, 3.0))

    def test_csv_without_columns_explains(self):
        f = self.tmp / "x.csv"
        f.write_text("a,b\n1,2\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "--job-col"):
            timings.load([str(f)])

    def test_output_folder_mtimes_are_estimated(self):
        job = self.tmp / "out" / "J300"
        job.mkdir(parents=True)
        for i in range(4):
            p = job / f"doc{i}.pdf"
            p.write_text("x")
            ts = (T0 + dt.timedelta(seconds=5 * i)).timestamp()
            os.utime(p, (ts, ts))
        ev, stats = timings.load([str(self.tmp / "out")])
        docs = timings.documents(ev)
        js = timings.jobs(ev, docs)
        self.assertEqual(stats["source"], "files")
        self.assertTrue(all(d.estimated for d in docs))
        self.assertEqual((js[0].job, js[0].docs, js[0].wall_s, js[0].max_gap_s), ("J300", 4, 15.0, 5.0))

    def test_since_until_and_unknown_job(self):
        log = self.tmp / "batch.log"
        write_log(log)
        ev, _ = timings.load([str(log)], since="2026-12-13T13:30:00")
        js = timings.jobs(ev, timings.documents(ev))
        self.assertEqual([j.job for j in js], ["J200"])
        with self.assertRaisesRegex(ValueError, "not found"):
            timings.compare(js, "J200", "J100")

    def test_cli_jobs_and_compare_write_new_folder_only(self):
        log = self.tmp / "batch.log"
        write_log(log, slow_template="T014")
        rc, out, _ = self.run_cli("timings", "jobs", log)
        self.assertEqual(rc, 0)
        self.assertIn("J200", out)
        dest = self.tmp / "r"
        rc, out, _ = self.run_cli("timings", "compare", log, "--slow", "J200", "--fast", "J100", "--out", dest)
        self.assertEqual(rc, 0)
        self.assertTrue((dest / "report.md").exists() and (dest / "compare.json").exists()
                        and (dest / "documents.csv").exists())
        rc, _, err = self.run_cli("timings", "jobs", log, "--out", dest)
        self.assertEqual(rc, 2)
        self.assertIn("exists", err)
        self.assertEqual(log.read_text(encoding="utf-8").count("jobId"), 40)   # inputs untouched

    def test_no_events_is_explained(self):
        log = self.tmp / "empty.log"
        log.write_text("2026-12-13 13:00:00 nothing useful\n", encoding="utf-8")
        rc, _, err = self.run_cli("timings", "jobs", log)
        self.assertEqual(rc, 2)
        self.assertIn("--job-regex", err)


if __name__ == "__main__":
    unittest.main()