"""1.1.8: dgh watch (continuous defect detection). Synthetic data only: the batch log below has the
shape of an xBatch BatchRunner log, with invented GUIDs, policy numbers and addresses."""
from __future__ import annotations

import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from lxml import etree

from docgenhandler import cli, preflight, watch

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "aaalife"
SAMPLE = FIX / "samples" / "T001_policy.masked.xml"

POL_A, POL_B = "9123456780", "9876543210"
G_A, G_B = f"KS_{POL_A}_100001__", f"AK_{POL_B}_100002__"


def batch_log(errlevel: int = 3, fatal: bool = True, skip_group: str = "State Amendatory Endorsement") -> str:
    t = "2026-12-10 10:2{}:{:02d}.{:03d}"
    w1, w2 = "[StandardInstantiationWorker_1]", "[StandardInstantiationWorker_2]"
    lines = [
        f"{t.format(1, 31, 79)} [main] 6604 INFO - BATRUN00100101I: xBatch begin.",
        f"{t.format(1, 31, 204)} [main] 6729 INFO - BATRUNSERVER_INFO: The job is running on DEVHOST01:9443, "
        "IP address(es): fe80:0:0:0:d194:e69d:b748:c502%eth0,10.1.2.3.",
        f"{t.format(1, 31, 319)} [main] 6844 DEBUG - OutputProfileDefinition: Output Profile ID = 103",
        f"{t.format(1, 34, 424)} {w1} 9949 DEBUG - [GUID={G_A}]JobInstantiation : The customer's BDTName is : TRM1801",
        f"{t.format(1, 34, 426)} {w2} 9951 DEBUG - [GUID={G_B}]JobInstantiation : The customer's BDTName is : TRM1801",
        f"{t.format(2, 1, 659)} {w1} 37184 WARN - [GUID={G_A}]InsertTextpiece : No text piece matching attribute "
        f"mappings and it is not required. Skip this text piece Content group name is {skip_group}",
        f"{t.format(2, 1, 810)} {w1} 37335 WARN - [GUID={G_A}]Failed to resolve OP field named TEST_OWNER_ADDR2 "
        "from Policies_DSG:OWNER1 : ADDRESS_LINE_2",
        f"{t.format(2, 1, 811)} {w2} 37336 WARN - [GUID={G_B}]Failed to resolve OP field named OWNER_NAME "
        "from Policies_DSG:OWNER1 : FULL_NAME",
    ]
    if fatal:
        for w, g in ((w1, G_A), (w2, G_B)):
            lines += [
                f"{t.format(2, 7, 177)} {w} 42702 FATAL - [GUID={g}]org.jdom.JDOMException",
                f"{t.format(2, 7, 179)} {w} 42704 FATAL - [GUID={g}]java.lang.NoClassDefFoundError: org.jdom.JDOMException",
                "at com.example.Engine.run(Engine.java:1)",
                "Caused by: java.lang.ClassNotFoundException: org.jdom.JDOMException",
                f"{t.format(2, 7, 217)} {w} 42742 FATAL - [GUID={g}]BATRUN3150 : The batch process cannot proceed "
                "because of fatal errors.",
            ]
        lines.append(f"{t.format(2, 7, 223)} [pool-3-thread-1] 42748 ERROR - IDocQueueStreamingWorker is interrupted.")
    lines += [f"{t.format(2, 7, 400)} [main] 42925 INFO - BATRUNJOB_IS_COMPLETE: Job has completed.",
              f"{t.format(2, 7, 400)} [main] 42925 INFO - BATRUNEXIT_W_ERRLEVEL: Exiting BatchRunner2 with error "
              f"level of {errlevel}",
              f"{t.format(2, 7, 401)} [main] 42926 INFO - Job takes 37862 ms."]
    return "\n".join(lines) + "\n"


def record(tweak=None) -> bytes:
    tree = etree.parse(str(SAMPLE))
    if tweak:
        tweak(tree.getroot())
    return etree.tostring(tree, xml_declaration=True, encoding="UTF-8")


def run(*argv) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cli.main([str(a) for a in argv])
    return rc, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="dgh-watch-"))
        self._env = {k: os.environ.get(k) for k in ("DGH_WORKSPACE", "DGH_NO_JOURNAL", "DGH_MASK_SALT")}
        os.environ["DGH_NO_JOURNAL"] = "1"
        os.environ["DGH_MASK_SALT"] = "unit-test-salt"

    def tearDown(self):
        shutil.rmtree(self.tmp, True)
        for k, v in self._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


class BatchLog(Base):
    def scan(self, text: str, cfg=None):
        p = self.tmp / "Batch_J1.log"
        p.write_text(text, encoding="utf-8")
        cfg = cfg or watch.load_config(ROOT / "engagements" / "aaalife" / "watch.toml")
        return watch.scan_log(p, watch.Redactor("s"), cfg)

    def test_one_cluster_per_missing_class(self):
        fs, job = self.scan(batch_log())
        cl = watch.cluster(fs)
        env = [c for c in cl.values() if c["check"] == "env.class_missing"]
        self.assertEqual(len(env), 1)
        self.assertEqual(env[0]["count"], 4)           # bare line + NoClassDef record (its Caused by is the same record), x2 docs
        self.assertEqual(env[0]["layer"], "environment")
        self.assertEqual(env[0]["templates"], ["TRM1801"])
        self.assertEqual(sorted(job["documents"].values()), ["failed", "failed"])
        self.assertEqual((job["server"], job["output_profile"], job["errlevel"]), ("DEVHOST01", "103", 3))
        # the lead sorts first
        self.assertEqual(sorted(cl.values(), key=watch._order)[0]["check"], "env.class_missing")

    def test_completed_but_nonzero_exit_is_called_out(self):
        fs, _ = self.scan(batch_log())
        f = next(f for f in fs if f.check == "batch.exit_nonzero")
        self.assertIn("although it logged 'Job has completed'", f.title)
        self.assertEqual(f.severity, "error")
        fs, _ = self.scan(batch_log(errlevel=0, fatal=False))
        self.assertFalse([f for f in fs if f.check.startswith(("batch.exit", "env."))])

    def test_required_content_and_test_fields(self):
        cfg = watch.load_config(None)
        cfg["required_content"] = ["State Amendatory Endorsement"]
        fs, _ = self.scan(batch_log(), cfg)
        skip = next(f for f in fs if f.check == "content.textpiece_skipped")
        self.assertEqual(skip.severity, "error")
        sev = {f.key.split("|")[0]: f.severity for f in fs if f.check == "binding.op_field_unresolved"}
        self.assertEqual(sev, {"TEST_OWNER_ADDR2": "info", "OWNER_NAME": "warning"})
        cfg["required_content"] = []
        fs, _ = self.scan(batch_log(), cfg)
        self.assertEqual(next(f for f in fs if f.check == "content.textpiece_skipped").severity, "warning")

    def test_no_identifiers_leave_the_scan(self):
        fs, job = self.scan(batch_log())
        blob = repr([vars(f) for f in fs]) + repr(job)
        for raw in (POL_A, POL_B, G_A, G_B, "10.1.2.3", "fe80:0:0:0"):
            self.assertNotIn(raw, blob)
        self.assertTrue(any(s.startswith("KS-") for s in job["documents"]))

    def test_debug_line_naming_a_template_is_not_a_signature(self):
        fs, _ = self.scan(batch_log(errlevel=0, fatal=False))
        self.assertFalse([f for f in fs if f.check.startswith("server.")])   # TRM1801 is the BDT name here

    def test_mock_post_batch_log(self):
        p = self.tmp / "Post_Batch.log"
        p.write_text("2026-12-09 18:00:02 robocopy exit code 16\n"
                     "2026-12-09 18:00:03 D:\\Shared\\xPression\\CustomerData\\Policy.XML not found\n"
                     "2026-12-09 18:00:04 java.lang.ClassNotFoundException: org.jdom.input.SAXBuilder\n"
                     "2026-12-09 18:00:05 robocopy exit code 1\n", encoding="utf-8")
        fs, _ = watch.scan_log(p, watch.Redactor("s"))
        self.assertEqual({f.check for f in fs},
                         {"delivery.robocopy_failed", "intake.file_missing", "env.class_missing"})


class Redaction(Base):
    def test_stable_with_salt_ordinal_without(self):
        a, b = watch.Redactor("x"), watch.Redactor("x")
        self.assertEqual(a.guid(G_A), b.guid(G_A))
        self.assertTrue(a.guid(G_A).startswith("KS-"))
        self.assertNotEqual(a.guid(G_A), watch.Redactor("y").guid(G_A))
        n = watch.Redactor("")
        self.assertFalse(n.stable)
        self.assertEqual(n.guid(G_A), "KS-#1")
        self.assertEqual(n.text(f"policy {POL_B} at 10.0.0.1"), "policy doc-#2 at <ip>")


class Intake(Base):
    def cfg(self):
        return watch.load_config(ROOT / "engagements" / "aaalife" / "watch.toml")

    def scan(self, data: bytes):
        p = self.tmp / "in.xml"
        p.write_bytes(data)
        return watch.scan_intake([p], watch.Redactor("s"), self.cfg(), {})

    def test_sample_passes_except_placeholder(self):
        fs, st = self.scan(record())
        self.assertEqual({f.check for f in fs}, {"policy.target_premium_placeholder"})  # masked CSZ is skipped
        self.assertEqual(st["records"], 1)

    def test_policy_rules_fire(self):
        def tweak(root):
            r = root.find("Print_Request")
            r.find("Contract/GUID").text = "OTHER"
            r.find("Header/Distribution_Location").text = "PRINT"
            r.find("Owner1/Address_Line_1").text = ""
            r.find("Header/Effective_Date").text = "2099-01-01"
            r.find("Header/Language").text = "KLINGON"
            r.find("Header/Extra_String").text = "TL1201ZZ"
        fs, _ = self.scan(record(tweak))
        got = {f.check: f for f in fs}
        for c in ("policy.guid_consistent", "policy.print_needs_owner_address", "policy.effective_not_after_print",
                  "policy.language_known", "policy.state_form_suffix"):
            self.assertIn(c, got)
        self.assertEqual(got["policy.guid_consistent"].severity, "error")
        self.assertNotIn(POL_A, repr([vars(f) for f in fs]))

    def test_unknown_rule_kind_is_an_error(self):
        rec = etree.fromstring(record()).find("Print_Request")
        with self.assertRaises(ValueError):
            watch.check_policy_rule(rec, {"name": "x", "kind": "nope"})

    def test_correlation_names_the_layer(self):
        fs, _ = BatchLog.scan(self, batch_log())
        _, st = self.scan(record())
        watch.correlate(fs, st)
        by = {f.key.split("|")[0]: f for f in fs if f.check == "binding.op_field_unresolved"}
        self.assertEqual(by["TEST_OWNER_ADDR2"].layer, "data")           # Owner1 has no Address_Line_2
        self.assertIn("absent in all 1 intake record", by["TEST_OWNER_ADDR2"].detail)
        self.assertEqual(by["OWNER_NAME"].layer, "binding")              # Owner1/Full_Name is present
        self.assertIn("present in 1 of 1", by["OWNER_NAME"].detail)


class Jobs(Base):
    def test_slow_and_small_jobs(self):
        p = self.tmp / "jobhistory.csv"
        rows = ["JOB_ID,DOCUMENT_ID,TEMPLATE,START_TIME,END_TIME"]
        for job, n, per, hour in (("J1", 20, 2, 1), ("J2", 20, 2, 2), ("J3", 20, 2, 3), ("J4", 5, 30, 4)):
            for k in range(n):
                s = k * per
                rows.append(f"{job},D{k:03d},T001,2026-12-01 0{hour}:{s // 60:02d}:{s % 60:02d},"
                            f"2026-12-01 0{hour}:{(s + per) // 60:02d}:{(s + per) % 60:02d}")
        p.write_text("\n".join(rows) + "\n", encoding="utf-8")
        fs = watch.scan_jobs([str(p)], watch.load_config(None))
        self.assertEqual({(f.check, f.subject) for f in fs}, {("jobs.slow", "job:J4"), ("jobs.volume_drop", "job:J4")})


class Ledger(Base):
    def setUp(self):
        super().setUp()
        self.ws = self.tmp / "ws"
        shutil.copytree(FIX, self.ws)
        shutil.copy(ROOT / "engagements" / "aaalife" / "watch.toml", self.ws / "watch.toml")
        for d in ("batch", "liberty", "intake", "jobhistory"):
            (self.ws / "inbox" / d).mkdir(parents=True)
        (self.ws / "inbox" / "intake" / "in.xml").write_bytes(record())

    def drop(self, name, text):
        (self.ws / "inbox" / "batch" / name).write_text(text, encoding="utf-8")

    def test_new_known_resolved_back(self):
        ws = ["--ws", self.ws]
        self.drop("J1.log", batch_log())
        rc, out, _ = run(*ws, "watch", "run")
        self.assertEqual(rc, 1, out)
        self.assertIn("NEW ", out)
        self.assertTrue((self.ws / "watch" / "digests" / "latest.md").exists())
        digest = (self.ws / "watch" / "digests" / "latest.md").read_text(encoding="utf-8")
        self.assertIn("Java class org.jdom.JDOMException", digest)
        for raw in (POL_A, POL_B, G_A):
            self.assertNotIn(raw, digest)
        led = (self.ws / "watch" / "ledger.json").read_text(encoding="utf-8")
        self.assertNotIn(POL_A, led)

        rc, out, _ = run(*ws, "watch", "run")                      # nothing new arrived
        self.assertEqual(rc, 0, out)
        self.assertIn("0 new", out)

        fp = next(l.split()[0] for l in run(*ws, "watch", "status")[1].splitlines() if "classpath" in l)
        rc, _, err = run(*ws, "watch", "ack", fp)
        self.assertEqual(rc, 2)
        self.assertIn("--note", err)
        self.assertEqual(run(*ws, "watch", "ack", fp, "--note", "known, CORE-770")[0], 0)
        self.assertNotIn(fp, run(*ws, "watch", "status")[1])
        self.assertIn(fp, run(*ws, "watch", "status", "--all")[1])

        self.drop("J2.log", batch_log(errlevel=0, fatal=False))   # two clean runs: fatal clusters go quiet
        run(*ws, "watch", "run")
        self.drop("J3.log", batch_log(errlevel=0, fatal=False))
        rc, out, _ = run(*ws, "watch", "run")
        self.assertRegex(out, r"[1-9]\d* resolved")

        self.drop("J4.log", batch_log())                            # it comes back
        rc, out, _ = run(*ws, "watch", "run")
        self.assertEqual(rc, 1)
        self.assertIn("BACK", out)
        self.assertNotIn(f"BACK {fp}", out)                         # acked stays acked

        rc, out, _ = run(*ws, "watch", "ticket", fp[:6])
        self.assertEqual(rc, 0)
        for heading in ("Impact", "Reproduction", "First divergent layer", "Retest scope", "Owner and disposition"):
            self.assertIn(heading, out)

    def test_doclist_drift(self):
        ws = ["--ws", self.ws]
        run(*ws, "watch", "run")
        dl = self.ws / "samples" / "likely_active_docs.csv"
        rows = dl.read_text(encoding="utf-8").splitlines()
        dl.write_text("\n".join(rows[:-1] + ["99999,BRAND_NEW_LETTER,Correspondences_Cat,0,1,10:00.0,Document,NULL"])
                      + "\n", encoding="utf-8")
        os.utime(dl, (dl.stat().st_atime, dl.stat().st_mtime + 5))
        rc, out, _ = run(*ws, "watch", "run")
        self.assertIn("New production document since the last export", out)
        self.assertIn("Document no longer in the export", out)

    def test_missing_sources_are_reported_not_fatal(self):
        shutil.rmtree(self.ws / "inbox" / "liberty")
        rc, out, _ = run("--ws", self.ws, "watch", "run")
        self.assertIn("source not found", out)

    def test_scan_one_off_and_flow(self):
        p = self.tmp / "x.log"
        p.write_text(batch_log(), encoding="utf-8")
        rc, out, _ = run("--ws", self.ws, "watch", "scan", p)
        self.assertEqual(rc, 1)
        self.assertIn("exit level 3", out)
        rc, out, _ = run("flow", "list")
        self.assertIn("watch", out)


if __name__ == "__main__":
    unittest.main()
