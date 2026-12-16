"""The 100-document gate, cross-platform (replaces run_gate.sh).

Two modes:
  rehearsal (default)  synthesise a corpus from the masked sample, inject defect shapes into a
                       candidate copy, and run the full chain. Results and the rehearsal
                       register stay under reports/<run>/; nothing touches the client tracker.
  real (--real)        baseline and candidate come from workspace.toml [paths] (real 4.6 and
                       23.4 exports in T0xx/ folders); results roll into the client tracker.

Stages: doctor, corpus, pre-flight validate, parity compare, tracker status, defects check.
Exit code is the worst stage code (0 pass, 1 findings, 2 tool or input error).
"""
from __future__ import annotations

import datetime as dt
import json
import shutil
from pathlib import Path

from . import compare, config, doctor, preflight, testdata, tracker
from .workspace import Workspace


def run(ws: Workspace, real: bool = False, count: int = 100, seed: int = 1, inject_count: int = 21,
        sample: Path | None = None, out: Path | None = None, log=print) -> dict:
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = out or (ws.paths["reports"] / f"gate-{'real' if real else 'rehearsal'}-{stamp}")
    if out.exists():
        raise FileExistsError(out)
    out.mkdir(parents=True)
    stages: dict[str, int] = {}

    log("== 1/6 doctor")
    env = doctor.collect()
    missing = doctor.missing_required(env)
    stages["doctor"] = 2 if missing else 0
    log("   missing: " + ", ".join(missing) if missing else "   toolchain ok")

    log("== 2/6 corpus")
    if real:
        base, cand = ws.require("baseline"), ws.require("candidate")
        for p in (base, cand):
            if not p.exists():
                raise FileNotFoundError(f"{p} not found; put the real exports there (T0xx/ folders) or run rehearsal mode")
        trk = ws.require("tracker")
    else:
        sample = sample or (ws.root / "samples" / "T001_policy.masked.xml")
        if not sample.exists():
            raise FileNotFoundError(f"sample {sample} not found")
        corpus = out / "corpus"
        corpus.mkdir()
        base, cand = corpus / "baseline", corpus / "candidate"
        r = testdata.synth(sample, base, count, seed)
        inj = testdata.inject(base, cand, inject_count, seed=7)
        log(f"   {r['documents']} baseline documents, {inj['mutated']} rehearsal mutations "
            f"(register {Path(inj['register']).name}, answers {Path(inj['answers']).name})")
        trk = out / "rehearsal-tracker"
        trk.mkdir()
        tracker.init(trk, [f"T{i:03d}" for i in range(1, count + 1)])
        shutil.copy(inj["register"], trk / "defects.csv")
        stages["corpus"] = 0

    log("== 3/6 pre-flight validate")
    pf = ws.path("preflight")
    cfg = preflight.load_config(pf) if pf and pf.exists() else {}
    results = preflight.validate_paths([base, cand], cfg)
    rep = preflight.write_reports(results, out / "preflight", "Pre-flight: baseline and candidate", stem="validate")
    s = rep["summary"]
    log(f"   {s['items']} files, {s['failed']} failed, {s['errors']} errors, {s['warnings']} warnings; codes {s['by_code']}")
    stages["preflight"] = 1 if s["failed"] else 0

    log("== 4/6 parity compare")
    rules = config.load(ws.path("rules")) if ws.path("rules") and ws.path("rules").exists() else config.load(None)
    rules.raster_dpi = 0
    parity = compare.compare(base, cand, rules, out / "parity" / "artifacts")
    compare.write_report(parity, out / "parity")
    failing = sum(1 for t in parity["templates"].values() if t["failing"])
    log(f"   {parity['counts']['templates']} templates, {failing} with differences, {parity['errors']} compare errors")
    # In a rehearsal the injected mutations include unparseable XML on purpose, so a compare error on the
    # candidate is an expected finding (1), not a tool error (2). With --real it stays 2: real files should parse.
    stages["compare"] = (2 if real else 1) if parity["errors"] else (0 if parity["pass"] else 1)

    log("== 5/6 tracker status")
    if not (trk / "inventory.csv").exists():
        tracker.init(trk, [f"T{i:03d}" for i in range(1, count + 1)])
    st = tracker.run_status(trk, [out / "parity" / "parity.json"], out / "status")
    log(f"   {st['counts']}")
    stages["tracker"] = 1 if st["defect_problems"] else 0

    log("== 6/6 defects register check")
    inv = trk / "inventory.csv"
    ids = {r["template_id"] for r in tracker.read_csv(inv)} if inv.exists() else None
    dp = trk / "defects.csv"
    problems = tracker.check_defects(tracker.read_csv(dp), ids) if dp.exists() else []
    log(f"   {len(problems)} problem(s)")
    stages["defects"] = 1 if problems else 0

    worst = max(stages.values())
    summary = {"mode": "real" if real else "rehearsal", "out": str(out), "stages": stages, "worst": worst,
               "preflight": s, "status_counts": st["counts"]}
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    log(f"report directory: {out}\nworst exit code: {worst} (0 pass, 1 findings, 2 tool/input error)")
    return summary


DEMO_LOG_BAD = """[12/9/26 9:00:01:000 EST] 0000002a QuartzScheduler_Worker-1 E Error 6017 running RunBatchJob
[12/9/26 9:00:01:002 EST] 0000002a QuartzScheduler_Worker-1 E CWNEN1000E: A JNDI operation on a java:comp/env name cannot be completed
[12/9/26 9:01:41:000 EST] 0000002a QuartzScheduler_Worker-1 E Error 6017 running RunBatchJob
"""
DEMO_LOG_GOOD = "[12/9/26 10:00:00:000 EST] 00000001 A CWWKF0011I: The server defaultServer is ready.\n"


def audit_demo(out: Path, log=print) -> int:
    """Offline audit demo: fixture server, run with findings, simulate the fix, rerun, diff."""
    import http.server
    import os
    import socket
    import threading
    import time
    from .audit import config as acfg, report as arep, runner as arun
    from .workspace import REPO
    root = out / "fixture"
    for d in ("wlp/lib/versions", "jdk", "pfish/Input", "pfish/Archive", "logs", "www/console"):
        (root / d).mkdir(parents=True, exist_ok=True)
    (root / "wlp/lib/versions/openliberty.properties").write_text("com.ibm.websphere.productVersion=25.0.0.12\n")
    (root / "jdk/release").write_text('JAVA_VERSION="21.0.5"\n')
    (root / "www/console/index.html").write_text("<h1>Admin console</h1>\n")
    (root / "pfish/Input/POLICY_20261209.xml").touch()
    old = root / "pfish/Archive/POLICY_20261206.zip"
    old.touch()
    t3 = time.time() - 3 * 86400
    os.utime(old, (t3, t3))
    (root / "logs/messages.log").write_text(DEMO_LOG_BAD)
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    handler = lambda *a, **k: http.server.SimpleHTTPRequestHandler(*a, directory=str(root / "www"), **k)  # noqa: E731
    http.server.SimpleHTTPRequestHandler.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        cfg_path = REPO / "examples" / "audit" / "demo.toml"
        vars_ = {"root": str(root), "port": str(port)}

        def one(name: str) -> dict:
            cfg = acfg.load(cfg_path, vars_)
            checks = arun.select(cfg)
            started = dt.datetime.now(dt.timezone.utc).astimezone()
            results = arun.run(cfg, checks)
            from . import __version__
            rep = arep.build(cfg, checks, results, started, __version__)
            arep.write(rep, out / name)
            c = rep["counts"]
            log(f"{name}: " + ", ".join(f"{c[k]} {k}" for k in arep.ORDER if c.get(k)))
            return rep
        log("== 1. first run: findings expected (stale archive, scheduler errors in the log)")
        r1 = one("run1")
        log("== 2. simulate the fix: archive receives today's file, log rotates clean")
        (root / "pfish/Archive/POLICY_20261209.zip").touch()
        (root / "logs/messages.log").write_text(DEMO_LOG_GOOD)
        log("== 3. second run")
        r2 = one("run2")
        log("== 4. what changed")
        for ch in arep.diff(r1, r2)["changes"]:
            log(f"  {ch['change']:<10} {ch['id']:<28} {ch.get('from')} -> {ch.get('to')}")
        log(f"reports: {out / 'run1' / 'report.html'}  {out / 'run2' / 'report.html'}")
    finally:
        srv.shutdown()
    return 0
