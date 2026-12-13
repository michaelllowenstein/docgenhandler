"""Tests for dgh audit: config validation, each check type against local fixtures, runner, reports."""
from __future__ import annotations

import http.server
import json
import os
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path

from docgenhandler import cli
from docgenhandler.audit import checks, config, report, runner


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class _Handler(http.server.BaseHTTPRequestHandler):
    server_version, sys_version = "fixture/1", ""

    def do_GET(self):
        if self.path == "/ok":
            body = b"<h1>Admin console</h1>"
            self.send_response(200)
        elif self.path == "/moved":
            body = b""
            self.send_response(302)
            self.send_header("Location", "/login")
        else:
            body = b"nope"
            self.send_response(404)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def cfg(self, body: str, name="a.toml") -> Path:
        p = self.tmp / name
        p.write_text(textwrap.dedent(body), encoding="utf-8")
        return p

    def one(self, body: str):
        cfg = config.load(self.cfg("[audit]\nname='t'\n" + textwrap.dedent(body)))
        return runner.run(cfg, cfg.checks, 2)[0]


class Config(Base):
    def bad(self, body, msg):
        with self.assertRaises(config.ConfigError) as cm:
            config.load(self.cfg(body))
        self.assertIn(msg, str(cm.exception))

    def test_rejects_unknown_key_missing_key_bad_ref_and_type(self):
        self.bad("[[check]]\nid='a'\ntype='tcp'\nhost='h'\nport=1\nprot=2\n", "unknown keys")
        self.bad("[[check]]\nid='a'\ntype='tcp'\nhost='h'\n", "missing ['port']")
        self.bad("[[check]]\nid='a'\ntype='dns'\nhost='h'\nrefs=['core-1']\n", "refs must look like")
        self.bad("[[check]]\nid='a'\ntype='ping'\n", "type must be one of")
        self.bad("[[check]]\nid='A b'\ntype='dns'\nhost='h'\n", "id must match")

    def test_vars_cycles_duplicates_and_argv(self):
        self.bad("[[check]]\nid='a'\ntype='dns'\nhost='${nope}'\n", "${nope} is not defined")
        self.bad("[[check]]\nid='a'\ntype='dns'\nhost='h'\ndepends_on=['b']\n"
                 "[[check]]\nid='b'\ntype='dns'\nhost='h'\ndepends_on=['a']\n", "dependency cycle")
        self.bad("[[check]]\nid='a'\ntype='dns'\nhost='h'\n[[check]]\nid='a'\ntype='dns'\nhost='h'\n", "duplicate id")
        self.bad("[[check]]\nid='a'\ntype='command'\nargv='ls -l'\n", "argv must be a non-empty list")

    def test_var_override(self):
        p = self.cfg("[vars]\nh='one'\n[[check]]\nid='a'\ntype='dns'\nhost='${h}'\n")
        self.assertEqual(config.load(p).checks[0].params["host"], "one")
        self.assertEqual(config.load(p, {"h": "two"}).checks[0].params["host"], "two")

    def test_example_configs_load(self):
        root = Path(__file__).resolve().parents[1]
        self.assertGreater(len(config.load(root / "examples/audit.example.toml").checks), 5)
        self.assertGreater(len(config.load(root / "examples/audit/demo.toml").checks), 5)


class Network(Base):
    def test_dns(self):
        r = self.one("[[check]]\nid='d'\ntype='dns'\nhost='localhost'\nexpect=['127.0.0.1','::1']\n")
        self.assertEqual(r.status, "pass", r.summary)
        r = self.one("[[check]]\nid='d'\ntype='dns'\nhost='localhost'\nexpect=['10.9.9.9']\n")
        self.assertEqual(r.status, "fail")
        r = self.one("[[check]]\nid='d'\ntype='dns'\nhost='no-such-host.invalid'\n")
        self.assertEqual(r.status, "fail")
        self.assertIn("does not resolve", r.summary)

    def test_tcp_open_closed_and_expect_closed(self):
        closed = _free_port()
        self.assertEqual(self.one(f"[[check]]\nid='t'\ntype='tcp'\nhost='127.0.0.1'\nport={self.port}\n").status, "pass")
        self.assertEqual(self.one(f"[[check]]\nid='t'\ntype='tcp'\nhost='127.0.0.1'\nport={closed}\n").status, "fail")
        self.assertEqual(self.one(f"[[check]]\nid='t'\ntype='tcp'\nhost='127.0.0.1'\nport={closed}\nexpect_closed=true\n").status, "pass")
        r = self.one(f"[[check]]\nid='t'\ntype='tcp'\nhost='127.0.0.1'\nport={self.port}\nexpect_closed=true\n")
        self.assertEqual(r.status, "fail")
        self.assertIn("still accepting", r.summary)

    def test_http(self):
        base = f"http://127.0.0.1:{self.port}"
        r = self.one(f"[[check]]\nid='h'\ntype='http'\nurl='{base}/ok'\ncontains='Admin'\n")
        self.assertEqual(r.status, "pass", r.summary)
        self.assertEqual(r.evidence["headers"]["Server"].strip(), "fixture/1")
        r = self.one(f"[[check]]\nid='h'\ntype='http'\nurl='{base}/moved'\nexpect_status=[302]\n")
        self.assertEqual((r.status, r.evidence["location"]), ("pass", "/login"))
        r = self.one(f"[[check]]\nid='h'\ntype='http'\nurl='{base}/x'\n")
        self.assertEqual(r.status, "fail")
        r = self.one(f"[[check]]\nid='h'\ntype='http'\nurl='{base}/x'\nseverity='warn'\n")
        self.assertEqual(r.status, "warn")

    @unittest.skipUnless(shutil.which("openssl"), "openssl CLI not available")
    def test_tls_self_signed(self):
        key, crt = self.tmp / "k.pem", self.tmp / "c.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "10",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=DNS:localhost",
                        "-keyout", str(key), "-out", str(crt)], check=True, capture_output=True)
        sctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        sctx.load_cert_chain(crt, key)
        srv = socket.create_server(("127.0.0.1", 0))
        port = srv.getsockname()[1]
        stop = threading.Event()

        def serve():
            srv.settimeout(0.2)
            while not stop.is_set():
                try:
                    conn, _ = srv.accept()
                except socket.timeout:
                    continue
                except OSError:
                    return
                try:
                    with sctx.wrap_socket(conn, server_side=True):
                        pass
                except (ssl.SSLError, OSError):
                    pass
        threading.Thread(target=serve, daemon=True).start()
        self.addCleanup(srv.close)
        self.addCleanup(stop.set)
        base = f"[[check]]\nid='s'\ntype='tls'\nhost='127.0.0.1'\nport={port}\nserver_name='localhost'\n"
        r = self.one(base)
        self.assertEqual(r.status, "fail")                 # self-signed: not trusted
        self.assertIn("not trusted", r.summary)
        self.assertIn("localhost", r.evidence["names"])
        r = self.one(base + "verify=false\n")
        self.assertEqual(r.status, "warn", r.summary)      # 10 days left < 30 warn_days
        cfgp = self.cfg(f"[audit]\nca_file='{crt}'\n" + base + "warn_days=5\n", "ca.toml")
        cfg = config.load(cfgp)
        r = runner.run(cfg, cfg.checks)[0]
        self.assertEqual(r.status, "pass", r.summary)
        self.assertTrue(r.evidence["verified"])


class HostEvidence(Base):
    def test_file_pattern_expect(self):
        f = self.tmp / "openliberty.properties"
        f.write_text("com.ibm.websphere.productVersion=25.0.0.12\n")
        body = f"[[check]]\nid='f'\ntype='file'\npath='{f}'\npattern='productVersion=(\\S+)'\n"
        r = self.one(body + "expect='25\\.0\\.0\\.12'\n")
        self.assertEqual((r.status, r.evidence["value"]), ("pass", "25.0.0.12"))
        r = self.one(body + "expect='24\\..*'\n")
        self.assertEqual(r.status, "fail")
        self.assertIn("expected", r.summary)
        r = self.one(f"[[check]]\nid='f'\ntype='file'\npath='{self.tmp}/missing'\n")
        self.assertIn("not found", r.summary)

    def test_dir_freshness_and_counts(self):
        d = self.tmp / "Archive"
        d.mkdir()
        old = d / "a.zip"
        old.write_text("x")
        os.utime(old, (time.time() - 3 * 86400,) * 2)
        body = f"[[check]]\nid='d'\ntype='dir'\npath='{d}'\n"
        self.assertEqual(self.one(body).status, "pass")
        r = self.one(body + "max_age_hours=24\n")
        self.assertEqual(r.status, "fail")
        self.assertIn("72", r.summary)
        self.assertEqual(self.one(body + "min_files=2\n").status, "fail")
        (d / "sub").mkdir()
        (d / "sub" / "b.zip").write_text("y")
        self.assertEqual(self.one(body + "max_age_hours=24\nrecursive=true\n").status, "pass")

    def test_log_patterns_and_age(self):
        d = self.tmp / "logs"
        d.mkdir()
        (d / "messages.log").write_text("ok\nE Error 6017 RunBatchJob\nE CWNEN1000E lookup\nE Error 6017\n")
        body = (f"[[check]]\nid='l'\ntype='log'\npath='{d}'\nmax_age_hours=1\n"
                "patterns=[{name='q', regex='\\b6017\\b', max=0}, {name='j', regex='CWNEN1000E'}]\n")
        r = self.one(body)
        self.assertEqual(r.status, "fail")
        self.assertEqual(r.evidence["counts"], {"q": 2, "j": 1})
        self.assertEqual(len(r.evidence["samples"]["q"]), 2)
        (d / "messages.log").write_text("clean\n")
        self.assertEqual(self.one(body).status, "pass")

    def test_command_and_redaction(self):
        py = sys.executable
        r = self.one(f"[[check]]\nid='c'\ntype='command'\nargv=['{py}','-c','print(\"version 21.0.5 password=hunter2\")']\n"
                     "pattern='version (\\S+)'\nexpect='21\\..*'\n")
        self.assertEqual(r.status, "pass", r.summary)
        self.assertNotIn("hunter2", json.dumps(r.evidence))
        r = self.one("[[check]]\nid='c'\ntype='command'\nargv=['dgh-no-such-tool']\n")
        self.assertEqual(r.status, "error")
        r = self.one(f"[[check]]\nid='c'\ntype='command'\nargv=['{py}','-c','import sys; sys.exit(3)']\n")
        self.assertEqual(r.status, "fail")


class Sql(Base):
    def test_readonly_guard(self):
        ok = ["SELECT @@VERSION", "select 1;", "WITH x AS (SELECT 1 AS a) SELECT a FROM x",
              "SELECT name FROM sys.databases WHERE name = 'drop table'", "SELECT last_update FROM t"]
        for q in ok:
            self.assertEqual(checks.readonly_sql(q), "", q)
        bad = ["DELETE FROM t", "SELECT 1; DROP TABLE t", "SELECT * INTO x FROM t", "EXEC sp_who",
               "UPDATE t SET a=1", "select 1 /* ; */; truncate table t"]
        for q in bad:
            self.assertNotEqual(checks.readonly_sql(q), "", q)

    def test_refuses_write_and_needs_env_credentials(self):
        r = self.one("[[check]]\nid='s'\ntype='sql'\nhost='h'\nquery='DELETE FROM t'\n")
        self.assertEqual(r.status, "error")
        self.assertIn("refused", r.summary)
        cfg = config.load(self.cfg("[[check]]\nid='s'\ntype='sql'\nhost='h'\nquery='SELECT 1'\n"))
        ctx = checks.Context(env={})
        r = runner.run(cfg, cfg.checks, 1, ctx)[0]
        self.assertEqual(r.status, "error")
        self.assertIn("DGP_SQL_USER", r.summary)


class RunnerAndReports(Base):
    def demo(self, extra=""):
        closed = _free_port()
        return self.cfg(f"""
            [audit]
            name = "t"
            environment = "TEST"
            [[check]]
            id = "a"
            type = "tcp"
            host = "127.0.0.1"
            port = {closed}
            refs = ["CORE-1"]
            [[check]]
            id = "b"
            type = "http"
            url = "http://127.0.0.1:{self.port}/ok"
            depends_on = ["a"]
            refs = ["CORE-1", "CORE-2"]
            [[check]]
            id = "c"
            type = "http"
            url = "http://127.0.0.1:{self.port}/ok"
            tags = ["web"]
            refs = ["CORE-2"]
            {extra}""")

    def test_dependency_skip_and_selection(self):
        cfg = config.load(self.demo())
        res = {r.id: r.status for r in runner.run(cfg, cfg.checks)}
        self.assertEqual(res, {"a": "fail", "b": "skip", "c": "pass"})
        self.assertEqual([c.id for c in runner.select(cfg, ["b"])], ["a", "b"])   # dependency kept
        self.assertEqual([c.id for c in runner.select(cfg, ["web"])], ["c"])
        self.assertEqual([c.id for c in runner.select(cfg, ["CORE-2"])], ["a", "b", "c"])
        self.assertEqual([c.id for c in runner.select(cfg, None, ["CORE-1"])], ["c"])

    def test_cli_run_writes_reports_and_refuses_existing_out(self):
        out = self.tmp / "run1"
        rc = cli.main(["audit", "run", str(self.demo()), "--out", str(out), "--quiet"])
        self.assertEqual(rc, 1)
        rep = json.loads((out / "report.json").read_text())
        self.assertEqual(rep["schema"], "docgenplus.audit/1")
        self.assertEqual(rep["refs"]["CORE-1"]["status"], "fail")
        self.assertEqual(rep["refs"]["CORE-2"]["status"], "skip")
        self.assertEqual(rep["counts"], {"fail": 1, "skip": 1, "pass": 1})
        for f in ("report.md", "report.html", "jira/CORE-1.txt", "jira/CORE-2.txt", ".complete"):
            self.assertTrue((out / f).exists(), f)
        self.assertIn("[FAIL]", (out / "jira" / "CORE-1.txt").read_text())
        self.assertEqual(cli.main(["audit", "run", str(self.demo()), "--out", str(out), "--quiet"]), 2)
        self.assertEqual(cli.main(["audit", "run", str(self.demo()), "--only", "c",
                                   "--out", str(self.tmp / "run2"), "--quiet"]), 0)
        self.assertEqual(cli.main(["audit", "plan", str(self.tmp / "missing.toml")]), 2)

    def test_strict_and_diff(self):
        warn = self.cfg(f"""
            [[check]]
            id = "w"
            type = "http"
            url = "http://127.0.0.1:{self.port}/x"
            severity = "warn"
            """, "w.toml")
        self.assertEqual(cli.main(["audit", "run", str(warn), "--out", str(self.tmp / "w1"), "--quiet"]), 0)
        self.assertEqual(cli.main(["audit", "run", str(warn), "--out", str(self.tmp / "w2"), "--quiet", "--strict"]), 1)

        good = self.cfg(f"""
            [[check]]
            id = "x"
            type = "http"
            url = "http://127.0.0.1:{self.port}/ok"
            """, "good.toml")
        bad = self.cfg(f"""
            [[check]]
            id = "x"
            type = "http"
            url = "http://127.0.0.1:{self.port}/missing"
            """, "bad.toml")
        cli.main(["audit", "run", str(good), "--out", str(self.tmp / "g"), "--quiet"])
        cli.main(["audit", "run", str(bad), "--out", str(self.tmp / "b"), "--quiet"])
        g = json.loads((self.tmp / "g/report.json").read_text())
        b = json.loads((self.tmp / "b/report.json").read_text())
        self.assertEqual(report.diff(g, b)["changes"][0]["change"], "regressed")
        self.assertEqual(report.diff(b, g)["changes"][0]["change"], "improved")
        self.assertEqual(report.diff(g, g)["changes"], [])
        self.assertEqual(cli.main(["audit", "diff", str(self.tmp / "g/report.json"), str(self.tmp / "b/report.json")]), 1)
        self.assertEqual(cli.main(["audit", "diff", str(self.tmp / "b/report.json"), str(self.tmp / "g/report.json")]), 0)


class DemoScript(unittest.TestCase):
    def test_demo_runs_end_to_end(self):
        import io
        from contextlib import redirect_stdout
        from docgenhandler import gate
        with tempfile.TemporaryDirectory() as t:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = gate.audit_demo(Path(t) / "demo")
            self.assertEqual(rc, 0, buf.getvalue()[-2000:])
            self.assertIn("improved   app-logs", buf.getvalue())
            self.assertIn("run2: 9 pass", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
