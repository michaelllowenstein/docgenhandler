"""dgh commands added on top of the docgenplus set (pre-flight, data, engine, mapping,
migration, Jira, matrix, progress, dashboard, sync, ops, tools, gate, workspace)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import tempfile
from pathlib import Path

from . import (dashboard, engine, gate, jira, mapping, matrix, migrate, ops, preflight, progress, sync, testdata,
               toolbox, tracker, workspace)


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _ws(a) -> workspace.Workspace:
    return workspace.load(getattr(a, "ws", None))


def _ws_or_none(a):
    try:
        return _ws(a)
    except (OSError, ValueError):
        return None


def _cfg(a, ws=None) -> dict:
    if getattr(a, "config", None):
        return preflight.load_config(a.config)
    ws = ws or _ws_or_none(a)
    p = ws.path("preflight") if ws else None
    return preflight.load_config(p) if p and p.exists() else {}


def _report(results, a, title, stem="report") -> int:
    if getattr(a, "report", None):
        preflight.write_reports(results, Path(a.report), title, stem)
    level = getattr(a, "level", "warning")
    shown = 0
    for r in results:
        for f in r.findings:
            if level == "error" and f.level != "error":
                continue
            if not getattr(a, "quiet", False) or f.level == "error":
                print(f)
                shown += 1
    s = preflight.summarize(results)
    print(f"{s['items']} item(s): {s['passed']} passed, {s['failed']} failed, {s['errors']} errors, "
          f"{s['warnings']} warnings" + (f"  -> {a.report}" if getattr(a, "report", None) else ""))
    return 1 if s["failed"] else 0


# ------------------------------------------------------------------ pre-flight (xpkit)

def cmd_pf_validate(a) -> int:
    ws = _ws_or_none(a)
    cfg = _cfg(a, ws)
    rc = _report(preflight.validate_paths(a.paths, cfg), a, "Pre-flight validation", "validate")
    progress.try_log(ws, f"pf validate {' '.join(map(str, a.paths))[:80]}: exit {rc}")
    return rc


def cmd_pf_profile(a) -> int:
    prof = preflight.profile(preflight.xml_files(a.paths), a.samples)
    Path(a.out).write_text(json.dumps(prof, indent=2), encoding="utf-8")
    print(f"{prof['files']} file(s), {len(prof['paths'])} paths -> {a.out}")
    return 0


def _load_profile(p: str) -> dict:
    """A saved profile (.json), or a folder / XML file to profile on the fly."""
    path = Path(p)
    if path.is_dir() or path.suffix.lower() == ".xml":
        return preflight.profile(preflight.xml_files([path]))
    return json.loads(path.read_text(encoding="utf-8"))


def cmd_pf_profile_diff(a) -> int:
    d = preflight.profile_diff(_load_profile(a.a), _load_profile(a.b), a.length_growth)
    if a.json:
        _print(d)
    else:
        for x in d:
            print(f"{x['change']:<12} {x['path']}" + (f"  {x.get('from')} -> {x.get('to')}" if "from" in x else ""))
        print(f"{len(d)} change(s)")
    return 1 if d else 0


def cmd_pf_infer_xsd(a) -> int:
    prof = preflight.profile(preflight.xml_files(a.paths))
    Path(a.out).write_text(preflight.infer_xsd(prof, a.typed), encoding="utf-8")
    print(f"wrote {a.out} from {prof['files']} file(s); review it before using it as a gate")
    return 0


def cmd_pf_normalize(a) -> int:
    out = Path(a.out)
    files = preflight.xml_files(a.paths)
    n = 0
    for f in files:
        rel = f.name if len(a.paths) == 1 and Path(a.paths[0]).is_file() else f.relative_to(
            next(Path(p) for p in a.paths if f.is_relative_to(Path(p)) or Path(p) == f))
        dest = out / rel
        if dest.exists():
            raise FileExistsError(dest)
        data, changes = preflight.normalize_bytes(f.read_bytes(), a.strip_doctype, a.fix_control_chars,
                                                  a.eol, a.pretty, a.c14n, a.source_encoding)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        if changes:
            n += 1
            print(f"{f}: {', '.join(changes)}")
    print(f"{len(files)} file(s) written to {out}, {n} changed")
    return 0


def cmd_pf_split(a) -> int:
    cfg = _cfg(a)
    if not cfg.get("record_xpath"):
        raise ValueError("split needs record_xpath in the config")
    written = preflight.split_file(Path(a.file), cfg, Path(a.out))
    print(f"{len(written)} file(s) -> {a.out}")
    return 0


def cmd_pf_mask(a) -> int:
    cfg = _cfg(a)
    if not cfg.get("mask"):
        cfg["mask"] = testdata.PRINT_REQUEST_MASK
    salt = a.salt or os.environ.get("DGH_MASK_SALT") or os.environ.get("XPKIT_SALT")
    out = Path(a.out)
    total = 0
    files = preflight.xml_files(a.paths)
    single = len(files) == 1 and Path(a.paths[0]).is_file() and out.suffix.lower() == ".xml"
    for f in files:
        if single:  # `-o name.masked.xml` for one file writes that file, not a folder
            dest = out
        else:
            dest = out / f.name if Path(a.paths[0]).is_file() else out / f.relative_to(Path(a.paths[0]))
        if dest.exists():
            raise FileExistsError(dest)
        total += preflight.mask_file(f, dest, cfg, salt or "")
    print(f"{len(files)} file(s), {total} value(s) masked -> {out}")
    return 0


def cmd_pf_transform(a) -> int:
    params = dict(p.split("=", 1) for p in a.param)
    for f in preflight.xml_files(a.paths):
        msgs = preflight.transform_file(Path(a.xslt), f, Path(a.out) / f.name, params)
        for m in msgs:
            print(f"{f.name}: {m}", file=sys.stderr)
    return 0


def cmd_pf_diff(a) -> int:
    d = preflight.diff_files(Path(a.a), Path(a.b), _cfg(a))
    _print(d) if a.json else [print(f"{x['kind']:<9} {x['path']}  {x['baseline']!r} -> {x['candidate']!r}") for x in d]
    print(f"{len(d)} difference(s)")
    return 1 if d else 0


def cmd_pf_verify(a) -> int:
    ws = _ws_or_none(a)
    rc = _report(preflight.verify_dirs(Path(a.baseline), Path(a.candidate), _cfg(a, ws)), a, "Output verification", "verify")
    progress.try_log(ws, f"pf verify {a.baseline} vs {a.candidate}: exit {rc}")
    return rc


def cmd_pf_words(a) -> int:
    """Word positions on one PDF page (points, top-left origin), to find an envelope-window box."""
    from . import printcheck
    pdf = Path(a.pdf)
    if not pdf.is_file():
        raise FileNotFoundError(f"{pdf} not found")
    if pdf.read_bytes()[:5] != b"%PDF-":
        raise ValueError(f"{pdf.name} is not a PDF. pf words reads PDF only; for PostScript convert first: "
                         f"gs -q -dSAFER -dBATCH -dNOPAUSE -sDEVICE=pdfwrite -o out.pdf {pdf.name}")
    ws, method = printcheck.words(pdf, a.page)
    if ws is None:
        print("no word positions: install Poppler (pdftotext) or pypdf", file=sys.stderr)
        return 2
    if a.box:
        box = [float(v) for v in a.box.split(",")]
        if len(box) != 4:
            raise ValueError("--box takes x0,y0,x1,y1 in points from the top-left corner")
        b = printcheck.block(ws, box)
        if b is None:
            print(f"no text inside {box} on page {a.page} ({method})")
            return 1
        print(f"block [{b['x0']:.1f}, {b['y0']:.1f}, {b['x1']:.1f}, {b['y1']:.1f}]  {b['words']} word(s)  ({method})")
        print(f"text  {b['text']}")
        return 0
    print(f"# page {a.page}, {len(ws)} word(s), points from top-left, method {method}")
    print("x0\ty0\tx1\ty1\ttext")
    for w in ws:
        print(f"{w['x0']:.1f}\t{w['y0']:.1f}\t{w['x1']:.1f}\t{w['y1']:.1f}\t{w['text']}")
    return 0


def cmd_pf_manifest(a) -> int:
    root, m = Path(a.dir), Path(a.manifest)
    if a.action == "create":
        if m.exists():
            raise FileExistsError(m)
        data = preflight.manifest_create(root)
        m.write_text(json.dumps(data, indent=2), encoding="utf-8")
        print(f"{len(data['files'])} file(s) sealed -> {m}")
        return 0
    found = preflight.manifest_check(root, json.loads(m.read_text(encoding="utf-8")))
    for f in found:
        print(f)
    print(f"{len(found)} problem(s)")
    return 1 if any(f.level == "error" for f in found) else 0


def cmd_pf_regress(a) -> int:
    rep = preflight.regress([Path(p) for p in a.inputs], Path(a.v46) if a.v46 else None,
                            Path(a.v234) if a.v234 else None, _cfg(a), Path(a.report))
    s = rep["summary"]
    print(f"{s['items']} item(s): {s['passed']} passed, {s['failed']} failed, {s['errors']} errors, "
          f"{s['warnings']} warnings -> {a.report}")
    return 1 if s["failed"] else 0


def cmd_pf_explain(a) -> int:
    if a.code.lower() == "all":
        for c in sorted(preflight.CODES):
            print(preflight.explain(c))
    else:
        print(preflight.explain(a.code))
    return 0


# ------------------------------------------------------------------ data

def cmd_data_synth(a) -> int:
    if Path(a.sample).is_dir():
        raise ValueError(f"{a.sample} is a folder; data synth takes ONE sample XML file (e.g. {a.sample}/<one file>.xml)")
    _print(testdata.synth(Path(a.sample), Path(a.out), a.count, a.seed, include_sample_as_t001=not a.no_sample))
    return 0


def cmd_data_inject(a) -> int:
    _print(testdata.inject(Path(a.src), Path(a.out), a.count, a.seed))
    return 0


def cmd_data_scenarios(a) -> int:
    for p in testdata.scenarios(Path(a.fixture), a.xpath, Path(a.out), tuple(int(x) for x in a.counts.split(","))):
        print(p)
    return 0


def cmd_lab_corpus(a) -> int:
    _print(testdata.lab_corpus(Path(a.root), a.seed))
    return 0


def cmd_lab_inject(a) -> int:
    r = testdata.lab_inject(Path(a.root), a.count, a.seed)
    print(f"mutated {r['mutated']} templates; answers sealed in {r['answers']} (do not open before scoring)")
    return 0


def cmd_lab_round(a) -> int:
    root = Path(a.root)
    if not (root / "templates" / "good").exists():
        testdata.lab_corpus(root, a.seed)
    testdata.lab_inject(root, a.count, a.inject_seed)
    for kind in ("good", "candidate"):
        out = root / "out" / ("baseline" if kind == "good" else "candidate")
        if out.exists():
            import shutil
            shutil.rmtree(out)
        engine.compose_batch(root / "templates" / kind, root / "data" / kind, out)
    rep = engine.parity(root / "out" / "baseline", root / "out" / "candidate", explain=False)
    (root / "out" / "comparison.json").write_text(json.dumps(rep, indent=2), encoding="utf-8")
    print(f"{rep['counts']}  -> {root / 'out' / 'comparison.json'}")
    print(f"triage each non-PASS id, write {root / 'answers' / 'my_diagnosis.csv'} (id,category), then: "
          f"dgh data score {root / 'answers' / 'mutation_log.json'} {root / 'answers' / 'my_diagnosis.csv'}")
    return 0


def cmd_data_score(a) -> int:
    _print(testdata.score(Path(a.answers), Path(a.diagnosis), a.minutes))
    return 0


# ------------------------------------------------------------------ engine / mapping

def cmd_engine_compose(a) -> int:
    params = dict(p.split("=", 1) for p in a.param)
    rep = engine.compose_batch(Path(a.templates), Path(a.data), Path(a.out), params)
    print(f"{rep['counts']}  -> {Path(a.out) / '_compose_report.json'}")
    return 0 if set(rep["counts"]) <= {"OK"} else 1


def cmd_engine_parity(a) -> int:
    rep = engine.parity(Path(a.baseline), Path(a.candidate))
    if a.out:
        Path(a.out).write_text(json.dumps(rep, indent=2), encoding="utf-8")
    for r in rep["items"]:
        if r["status"] != "PASS":
            print(f"{r['status']:<8} {r['id']}" + "".join(f"\n         {d['path']}: {d['baseline']!r} -> {d['candidate']!r}"
                                                         for d in r["diffs"][:3]))
    print(rep["counts"])
    return 0 if set(rep["counts"]) <= {"PASS"} else 1


def cmd_map_scaffold(a) -> int:
    out = Path(a.out)
    if out.exists() and not a.force:
        raise FileExistsError(f"{out} exists (use --force to overwrite)")
    print(f"{mapping.scaffold(Path(a.sample), out)} leaf path(s) -> {out}")
    return 0


def cmd_map_apply(a) -> int:
    from lxml import etree
    spec = mapping.read_spec(Path(a.spec))
    tree, issues = mapping.apply(spec, etree.parse(a.source, preflight.secure_parser()))
    tree.write(a.out, xml_declaration=True, encoding="UTF-8", pretty_print=True)
    for i in issues[: a.limit]:
        print("issue: " + "  ".join(f"{k}={v}" for k, v in i.items()))
    if len(issues) > a.limit:
        print(f"... {len(issues) - a.limit} more issue(s) (raise --limit)")
    print(f"wrote {a.out}; {len(issues)} issue(s)")
    return 1 if issues else 0


def cmd_map_coverage(a) -> int:
    rep = mapping.coverage(mapping.read_spec(Path(a.spec)), preflight.xml_files(a.paths))
    if a.json:
        _print(rep)
    else:
        print(f"{rep['files']} file(s), {rep['spec_rows']} spec row(s), mapped ratio {rep['mapped_ratio']}")
        for k, v in rep["missing_sources"].items():
            print(f"  missing in {v:>3} file(s): {k}")
        for k, v in list(rep["unmapped_leaves"].items())[: a.limit]:
            print(f"  unmapped in {v:>3} file(s): {k}")
        if len(rep["unmapped_leaves"]) > a.limit:
            print(f"  ... {len(rep['unmapped_leaves']) - a.limit} more (use --json)")
    return 1 if rep["missing_sources"] else 0


# ------------------------------------------------------------------ migration / jira / matrix

def cmd_migrate_plan(a) -> int:
    ws = _ws(a)
    doclist = Path(a.doclist) if a.doclist else ws.require("doclist")
    deadline = dt.date.fromisoformat(a.deadline) if a.deadline else ws.deadline
    if not deadline:
        raise ValueError("no deadline: pass --deadline or set [workspace] deadline")
    from . import config as rules_cfg
    rules = rules_cfg.load(ws.path("rules")).inventory if ws.path("rules") and ws.path("rules").exists() else None
    mx = matrix.read(ws.path("matrix")) if ws.path("matrix") else []
    st = []
    out = Path(a.out) if a.out else ws.paths["reports"] / "migration"
    p = migrate.plan(doclist, deadline, a.capacity, today=dt.date.fromisoformat(a.today) if a.today else None,
                     rules=rules, matrix=mx, tracker_rows=st, reserve_days=a.reserve)
    migrate.write(p, out)
    print(migrate.markdown(p).split("\n## Stage path")[0])
    print(f"-> {out / 'migration_path.csv'} and migration_path.md")
    progress.try_log(ws, f"migrate plan: {p['summary']['in_scope']} in scope, {p['summary']['required_per_day']}/day required")
    return 0


def cmd_jira_summary(a) -> int:
    ws = _ws(a)
    paths = [Path(p) for p in a.csv] or [p for p in ws.jira if p.exists()]
    if not paths:
        raise ValueError("no Jira CSV given and none configured in workspace.toml [paths] jira")
    rows = jira.read(paths)
    s = jira.summarize(rows, watch=a.watch or [g.key for g in ws.gates[:0]])
    g = jira.gates(rows, ws.gates) if ws.gates else None
    if a.json:
        _print({"summary": s, "gates": g})
    else:
        print(jira.markdown(s, g))
    return 0


def cmd_matrix_add(a) -> int:
    ws = _ws(a)
    vals = {k: getattr(a, k) for k in matrix.COLS if getattr(a, k, None) is not None}
    vals.setdefault("environment", "DEV")
    row = matrix.add(ws.require("matrix"), vals)
    print(f"added {row['case_id']} ({row['template_id']} {row['workflow']} {row['scenario']}) status {row['status']}")
    progress.try_log(ws, f"matrix add {row['case_id']} {row['template_id']}", refs=[row["defect_id"]] if row["defect_id"] else [])
    return 0


def cmd_matrix_set(a) -> int:
    ws = _ws(a)
    vals = {"status": a.status, "actual_result": a.actual, "evidence_reference": a.evidence, "defect_id": a.defect,
            "job_or_request_id": a.job, "executed_at_with_timezone": a.at, "template_version": a.version,
            "baseline_reference": a.baseline, "expected_result": a.expected}
    row = matrix.update(ws.require("matrix"), a.case_id, vals)
    print(f"{row['case_id']} -> {row['status']}")
    kind = "fix" if row["status"] in ("PASS", "APPROVED_DIFFERENCE") else "defect" if row["status"] == "FAIL" else "run"
    progress.try_log(ws, f"{row['case_id']} {row['template_id']} {row['workflow']} -> {row['status']}", kind,
                     [row["defect_id"]] if row["defect_id"] else [])
    return 0


def cmd_matrix_list(a) -> int:
    ws = _ws(a)
    rows = matrix.read(ws.require("matrix"))
    if a.status:
        rows = [r for r in rows if r["status"] == a.status.upper()]
    if a.template:
        rows = [r for r in rows if r["template_id"] == a.template]
    for r in rows:
        print(f"{r['case_id']:<7} {r['status']:<20} {r['environment']:<5} {r['template_id']:<24} {r['workflow']:<12} "
              f"{r['scenario'][:30]:<30} {r['defect_id']}")
    print(f"{len(rows)} case(s)")
    return 0


def cmd_matrix_check(a) -> int:
    ws = _ws(a)
    problems = matrix.check(matrix.read(ws.require("matrix")))
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


def cmd_matrix_coverage(a) -> int:
    ws = _ws(a)
    _print(matrix.coverage(matrix.read(ws.require("matrix")), ws.target_templates))
    return 0


# ------------------------------------------------------------------ progress / dashboard

def cmd_log(a) -> int:
    ws = _ws(a)
    ev = progress.log(ws, " ".join(a.text), a.kind, a.ref)
    print(f"logged {ev['kind']} at {ev['ts']}")
    return 0


def cmd_snapshot(a) -> int:
    ws = _ws(a)
    m = progress.snapshot(ws, dt.date.fromisoformat(a.date) if a.date else None)
    _print(m) if a.json else print(f"snapshot {m['date']}: {m['templates_passed']} templates passing, "
                                   f"{m['cases']} cases, {m['defects_open']} client defects open, "
                                   f"{m['jira_open'] + m['jira_active']} Jira unresolved")
    return 0


def cmd_dash(a) -> int:
    dashboard.enable_vt()
    ws = _ws(a)
    sys.stdout.write(dashboard.render(ws, color=not a.no_color, ascii_only=True if a.ascii else None,
                                      width=a.width, today=dt.date.fromisoformat(a.date) if a.date else None))
    return 0


def cmd_standup(a) -> int:
    ws = _ws(a)
    text = progress.standup(ws, dt.date.fromisoformat(a.date) if a.date else None)
    print(text)
    if a.save:
        out = ws.paths["reports"] / f"standup-{(a.date or dt.date.today().isoformat()).replace('-', '')}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"-> {out}")
    return 0


def cmd_today(a) -> int:
    """Morning routine in one command: snapshot, dashboard, standup draft."""
    ws = _ws(a)
    progress.snapshot(ws)
    dashboard.enable_vt()
    sys.stdout.write(dashboard.render(ws, color=not a.no_color, ascii_only=True if a.ascii else None))
    print()
    text = progress.standup(ws)
    print(text)
    if getattr(a, "save", False):
        out = ws.paths["reports"] / f"standup-{dt.date.today().strftime('%Y%m%d')}.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"-> {out}")
    return 0


def cmd_ws_show(a) -> int:
    ws = _ws(a)
    print(f"workspace {ws.root}\n  name {ws.name}\n  deadline {ws.deadline} ({ws.days_left()} days)\n"
          f"  target {ws.target_templates} templates")
    for k, v in ws.paths.items():
        state = "" if not str(v) or str(v) == "." else ("ok" if v.exists() else "missing")
        print(f"  {k:<10} {v if str(v) not in ('', '.') else '(not set)'}  {state}")
    for j in ws.jira:
        print(f"  jira       {j}  {'ok' if j.exists() else 'missing'}")
    print(f"  gates      {len(ws.gates)}")
    return 0


def cmd_ws_init(a) -> int:
    print(f"created {workspace.init(Path(a.dir), a.name, a.deadline, a.target)}")
    return 0


# ------------------------------------------------------------------ sync / ops / tools / gate

def cmd_sync(a) -> int:
    repo = Path(a.repo) if getattr(a, "repo", None) else workspace.REPO
    if a.action == "pack":
        out = Path(a.out) if a.out else Path.cwd() / f"docgenhandler-{dt.datetime.now():%Y%m%d-%H%M}.zip"
        _print(sync.pack(repo, out))
        return 0
    if not a.zip:
        raise ValueError(f"sync {a.action} needs the bundle: dgh sync {a.action} <zip>"
                         + (" [dest]" if a.action in ("plan", "apply") else ""))
    if a.action == "verify":
        problems = sync.verify(Path(a.zip))
        for p in problems:
            print(p)
        print("ok" if not problems else f"{len(problems)} problem(s)")
        return 1 if problems else 0
    dest = Path(a.dest) if a.dest else repo
    res = sync.plan(Path(a.zip), dest) if a.action == "plan" else sync.apply(Path(a.zip), dest)
    verb = "would" if a.action == "plan" else "did"
    print(f"zip from {res['host']} at {res['created']} (commit {res['commit']})")
    for k in ("new", "changed", "merge"):
        for rel in res[k]:
            print(f"  {k:<8} {rel}")
    print(f"{verb}: {len(res['new'])} new, {len(res['changed'])} changed, {len(res['merge'])} merged, "
          f"{len(res['same'])} unchanged; {len(res['local_only'])} local-only file(s) kept")
    return 0


def cmd_ops_logscan(a) -> int:
    since = dt.datetime.fromisoformat(a.since) if a.since else None
    extra = dict(x.split("=", 1) for x in a.pattern)
    rep = ops.logscan([Path(p) for p in a.paths], extra, since)
    if a.json:
        _print(rep)
    else:
        print(f"{len(rep['files'])} file(s); severity {rep['severity']}")
        for k, v in rep["counts"].items():
            if v:
                print(f"  {k:<22} {v:>6}  first {rep['first'].get(k, '')}  last {rep['last'].get(k, '')}")
        if not any(rep["counts"].values()):
            print("  no known failure signatures found")
    return 1 if any(v for k, v in rep["counts"].items() if k not in ops.INFO) else 0


def cmd_ops_reconcile(a) -> int:
    if not (a.input or a.archive or a.output):
        raise ValueError("ops reconcile needs at least one of --input, --archive, --output (the PFISH folders)")
    rep = ops.reconcile(Path(a.input) if a.input else None, Path(a.archive) if a.archive else None,
                        Path(a.output) if a.output else None, a.glob, a.key, a.stale)
    if a.json:
        _print(rep)
    else:
        for r in rep["items"]:
            if r["state"] != "complete" or a.all:
                print(f"  {r['state']:<20} {r['key']}  in={r['input']} arc={r['archive']} out={r['output']} {r['input_since']}")
        print(rep["summary"])
    return 1 if any(k in rep["summary"] for k in ("stuck_in_input", "archived_no_output")) else 0


def cmd_tools(a) -> int:
    if a.action == "list":
        for t in toolbox.tools():
            print(f"  {t['name']:<22} {t['description']}" + (f"  [{', '.join(t['tags'])}]" if t["tags"] else ""))
        return 0
    if a.action == "info":
        _print(toolbox.describe(toolbox.find(a.name)))
        return 0
    if a.action == "new":
        # `tools new NAME --description X` and `tools new --description X NAME` both work
        np = argparse.ArgumentParser(prog="dgh tools new")
        np.add_argument("name")
        np.add_argument("--lang", default=a.lang)
        np.add_argument("--description", default=a.description)
        n = np.parse_args(([a.name] if a.name else []) + list(a.args or []))
        print(f"created {toolbox.new(n.name, n.lang, n.description or n.name)}")
        return 0
    return toolbox.run(a.name, a.args)


def _timings_load(a):
    from . import timings
    opts = {k: getattr(a, k) for k in ("job_regex", "doc_regex", "template_regex", "start_regex", "end_regex",
                                       "since", "until", "job_col", "doc_col", "start_col", "end_col", "template_col")}
    events, stats = timings.load(a.paths, a.source, **{k: v for k, v in opts.items() if v})
    if not events:
        raise ValueError(f"no usable events in {stats}. For logs, check --job-regex/--doc-regex against a "
                         "sample line; for CSV, name the columns with --job-col/--start-col/--end-col.")
    docs = timings.documents(events)
    js = timings.jobs(events, docs, timings.load_deploys(a.deploys))
    return timings, events, stats, docs, js


def cmd_timings_jobs(a) -> int:
    timings, events, stats, docs, js = _timings_load(a)
    print(f"{stats['source']}: {stats.get('files', 0)} file(s), {stats['events']} events, {len(js)} job(s), "
          f"{len(docs)} document(s)  (read-only; times as written, no time-zone conversion)")
    print(timings.job_table(js))
    if a.out:
        print(f"wrote {timings.write(Path(a.out), docs, js, stats)}")
    progress.try_log(_ws_or_none(a), f"timings jobs: {len(js)} job(s) from {stats['source']}")
    return 0


def cmd_timings_compare(a) -> int:
    timings, events, stats, docs, js = _timings_load(a)
    c = timings.compare(js, a.slow, a.fast)
    if a.json:
        print(json.dumps(c, indent=1, default=str))
    else:
        print(f"slow {a.slow} vs fast {a.fast}  ({stats['source']}, read-only)")
        print(timings.compare_text(c))
    if a.out:
        print(f"wrote {timings.write(Path(a.out), docs, js, stats, c)}")
    progress.try_log(_ws_or_none(a), f"timings compare: slow {a.slow} vs fast {a.fast}")
    return 0


def cmd_selftest(a) -> int:
    import unittest
    root = workspace.REPO
    if not (root / "tests").is_dir():
        raise OSError(f"no tests/ folder under {root} (selftest needs the repo checkout)")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root))
    res = unittest.TextTestRunner(verbosity=2 if a.verbose else 1).run(suite)
    return 0 if res.wasSuccessful() else 1


def cmd_flow(a) -> int:
    from . import flows
    ws = _ws_or_none(a)
    if a.name in (None, "list"):
        sys.stdout.write(flows.listing())
        return 0
    if a.name == "export":
        kind = a.assign[0] if a.assign else ""
        if kind not in ("make", "just"):
            raise ValueError("usage: dgh flow export make|just [--write]")
        text = flows.export_make() if kind == "make" else flows.export_just()
        if a.write:
            target = workspace.REPO / ("Makefile" if kind == "make" else "justfile")
            target.write_text(text, encoding="utf-8", newline="\n")
            print(f"wrote {target}")
        else:
            sys.stdout.write(text)
        return 0
    if a.name == "guide":
        target = a.assign[0] if a.assign and "=" not in a.assign[0] else None
        if not target:
            target = flows.parse_assignments([x for x in a.assign if "=" in x]).get("FLOW") or None
        sys.stdout.write(flows.guide(ws, target))
        return 0
    if a.name not in flows.BY_NAME:
        raise ValueError(f"no flow {a.name!r}; run: dgh flow list")
    given = flows.parse_assignments(a.assign)
    dry = a.dry_run or given.pop("DRY", "") not in ("", "0")
    return flows.run_flow(flows.BY_NAME[a.name], given, ws, dry_run=dry)


def cmd_gate(a) -> int:
    ws = _ws(a)
    s = gate.run(ws, real=a.real, count=a.count, seed=a.seed, inject_count=a.inject,
                 sample=Path(a.sample) if a.sample else None, out=Path(a.out) if a.out else None)
    progress.try_log(ws, f"gate ({s['mode']}): worst exit {s['worst']}, status {s['status_counts']}")
    return s["worst"]


def cmd_audit_demo(a) -> int:
    out = Path(a.out) if a.out else Path(tempfile.mkdtemp(prefix="dgh-audit-demo-"))
    return gate.audit_demo(out)


# ------------------------------------------------------------------ registration

def _pf_common(s, report=True):
    s.add_argument("-c", "--config", help="xpkit-style JSON or TOML (default: workspace preflight.toml)")
    if report:
        s.add_argument("-r", "--report", help="write JSON, JUnit and HTML here")
        s.add_argument("-q", "--quiet", action="store_true", help="print errors only")
        s.add_argument("--level", choices=["warning", "error"], default="warning")


def register(sub) -> None:
    from . import soap, watch
    watch.register(sub)
    soap.register(sub)
    pf = sub.add_parser("pf", help="pre-flight and output checks (xpkit commands)").add_subparsers(dest="pfcmd", required=True)
    s = pf.add_parser("validate", help="parser safety, XSD, fields, keys, rules, code page")
    s.add_argument("paths", nargs="+")
    _pf_common(s)
    s.set_defaults(fn=cmd_pf_validate)
    s = pf.add_parser("profile", help="structural fingerprint of XML files")
    s.add_argument("paths", nargs="+")
    s.add_argument("-o", "--out", required=True)
    s.add_argument("--samples", type=int, default=0, help="keep up to N sample values per path (off by default)")
    s.set_defaults(fn=cmd_pf_profile)
    s = pf.add_parser("profile-diff", help="drift between two profiles or two folders")
    s.add_argument("a")
    s.add_argument("b")
    s.add_argument("--length-growth", type=float, default=0.0, help="flag max length growth above this ratio")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_pf_profile_diff)
    s = pf.add_parser("infer-xsd", help="permissive shape XSD from real samples")
    s.add_argument("paths", nargs="+")
    s.add_argument("-o", "--out", required=True)
    s.add_argument("--typed", action="store_true")
    s.set_defaults(fn=cmd_pf_infer_xsd)
    s = pf.add_parser("normalize", help="clean UTF-8 copies")
    s.add_argument("paths", nargs="+")
    s.add_argument("-o", "--out", required=True)
    s.add_argument("--strip-doctype", action="store_true")
    s.add_argument("--fix-control-chars", action="store_true")
    s.add_argument("--eol", choices=["lf", "crlf"], default="lf")
    s.add_argument("--pretty", action="store_true")
    s.add_argument("--c14n", action="store_true")
    s.add_argument("--source-encoding")
    s.set_defaults(fn=cmd_pf_normalize)
    s = pf.add_parser("split", help="one file per record, wrapper kept")
    s.add_argument("file")
    s.add_argument("-o", "--out", required=True)
    _pf_common(s, report=False)
    s.set_defaults(fn=cmd_pf_split)
    s = pf.add_parser("mask", help="deterministic pseudonymisation (salt from --salt or DGH_MASK_SALT)")
    s.add_argument("paths", nargs="+")
    s.add_argument("-o", "--out", required=True)
    s.add_argument("--salt")
    _pf_common(s, report=False)
    s.set_defaults(fn=cmd_pf_mask)
    s = pf.add_parser("transform", help="apply an XSLT 1.0 mapping")
    s.add_argument("paths", nargs="+")
    s.add_argument("--xslt", required=True)
    s.add_argument("-o", "--out", required=True)
    s.add_argument("--param", action="append", default=[])
    s.set_defaults(fn=cmd_pf_transform)
    s = pf.add_parser("diff", help="semantic XML diff with config ignore/sort/tolerance rules")
    s.add_argument("a")
    s.add_argument("b")
    s.add_argument("--json", action="store_true")
    _pf_common(s, report=False)
    s.set_defaults(fn=cmd_pf_diff)
    s = pf.add_parser("verify", help="pair two output folders and compare by type")
    s.add_argument("baseline")
    s.add_argument("candidate")
    _pf_common(s)
    s.set_defaults(fn=cmd_pf_verify)
    s = pf.add_parser("words", help="word positions on a PDF page (find an address-window box, CORE-671)")
    s.add_argument("pdf")
    s.add_argument("--page", type=int, default=1)
    s.add_argument("--box", help="x0,y0,x1,y1 in points from the top-left: print the text block inside it")
    s.set_defaults(fn=cmd_pf_words)
    s = pf.add_parser("manifest", help="SHA-256 evidence manifest")
    s.add_argument("action", choices=["create", "check"])
    s.add_argument("dir")
    s.add_argument("manifest")
    s.set_defaults(fn=cmd_pf_manifest)
    s = pf.add_parser("regress", help="validate inputs and verify outputs in one run")
    s.add_argument("--inputs", nargs="*", default=[])
    s.add_argument("--v46")
    s.add_argument("--v234")
    s.add_argument("-c", "--config")
    s.add_argument("-r", "--report", required=True)
    s.set_defaults(fn=cmd_pf_regress)
    s = pf.add_parser("explain", help="describe a finding code (or 'all')")
    s.add_argument("code")
    s.set_defaults(fn=cmd_pf_explain)

    da = sub.add_parser("data", help="test data preparation").add_subparsers(dest="dacmd", required=True)
    s = da.add_parser("synth", help="N synthetic documents shaped like a (masked) sample")
    s.add_argument("sample")
    s.add_argument("--out", required=True)
    s.add_argument("--count", type=int, default=100)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--no-sample", action="store_true", help="do not copy the sample in as T001")
    s.set_defaults(fn=cmd_data_synth)
    s = da.add_parser("inject", help="copy a corpus and mutate it into open-defect shapes (rehearsal only)")
    s.add_argument("src")
    s.add_argument("--out", required=True)
    s.add_argument("--count", type=int, default=21)
    s.add_argument("--seed", type=int, default=7)
    s.set_defaults(fn=cmd_data_inject)
    s = da.add_parser("scenarios", help="zero/one/many variants of a repeating element")
    s.add_argument("fixture")
    s.add_argument("--xpath", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--counts", default="0,1,3")
    s.set_defaults(fn=cmd_data_scenarios)
    s = da.add_parser("lab-corpus", help="48-template XSL drill corpus")
    s.add_argument("root")
    s.add_argument("--seed", type=int, default=42)
    s.set_defaults(fn=cmd_lab_corpus)
    s = da.add_parser("lab-inject", help="hidden-answer defects for the drill")
    s.add_argument("root")
    s.add_argument("--count", type=int, default=22)
    s.add_argument("--seed", type=int)
    s.set_defaults(fn=cmd_lab_inject)
    s = da.add_parser("lab-round", help="corpus (if needed) + inject + compose both + parity")
    s.add_argument("root")
    s.add_argument("--count", type=int, default=22)
    s.add_argument("--seed", type=int, default=42)
    s.add_argument("--inject-seed", type=int)
    s.set_defaults(fn=cmd_lab_round)
    s = da.add_parser("score", help="grade a triage diagnosis against the answer key")
    s.add_argument("answers")
    s.add_argument("diagnosis")
    s.add_argument("--minutes", type=float)
    s.set_defaults(fn=cmd_data_score)

    en = sub.add_parser("engine", help="XSLT composition analogue").add_subparsers(dest="encmd", required=True)
    s = en.add_parser("compose", help="TEMPLATES(dir|.xsl) x DATA(dir|.xml) -> OUT")
    s.add_argument("templates")
    s.add_argument("data")
    s.add_argument("--out", required=True)
    s.add_argument("--param", action="append", default=[])
    s.set_defaults(fn=cmd_engine_compose)
    s = en.add_parser("parity", help="canonical comparison of two compose runs")
    s.add_argument("baseline")
    s.add_argument("candidate")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_engine_parity)

    mp = sub.add_parser("map", help="field mapping specs for the migration path").add_subparsers(dest="mpcmd", required=True)
    s = mp.add_parser("scaffold")
    s.add_argument("sample")
    s.add_argument("--out", required=True)
    s.add_argument("--force", action="store_true")
    s.set_defaults(fn=cmd_map_scaffold)
    s = mp.add_parser("apply")
    s.add_argument("spec")
    s.add_argument("source")
    s.add_argument("--out", required=True)
    s.add_argument("--limit", type=int, default=20, help="issues to print")
    s.set_defaults(fn=cmd_map_apply)
    s = mp.add_parser("coverage")
    s.add_argument("spec")
    s.add_argument("paths", nargs="+")
    s.add_argument("--json", action="store_true")
    s.add_argument("--limit", type=int, default=25)
    s.set_defaults(fn=cmd_map_coverage)

    mg = sub.add_parser("migrate", help="migration path generation").add_subparsers(dest="mgcmd", required=True)
    s = mg.add_parser("plan", help="document list -> per-template actions, waves, dates, stages")
    s.add_argument("--doclist")
    s.add_argument("--deadline")
    s.add_argument("--capacity", type=float, default=0, help="templates per business day (default: what the deadline needs)")
    s.add_argument("--reserve", type=int, default=3, help="business days held back for TEST, UAT and cutover")
    s.add_argument("--today")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_migrate_plan)

    jr = sub.add_parser("jira", help="Jira CSV exports").add_subparsers(dest="jrcmd", required=True)
    s = jr.add_parser("summary")
    s.add_argument("csv", nargs="*")
    s.add_argument("--watch", action="append")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_jira_summary)

    mx = sub.add_parser("matrix", help="template validation matrix").add_subparsers(dest="mxcmd", required=True)
    s = mx.add_parser("add")
    for c in ("case_id", "environment", "template_version", "source_system", "fixture_id", "scenario",
              "baseline_reference", "expected_result", "owner", "defect_id", "evidence_reference",
              "job_or_request_id", "actual_result", "executed_at_with_timezone", "status"):
        s.add_argument(f"--{c.replace('_', '-')}", dest=c)
    s.add_argument("--template", dest="template_id", required=True)
    s.add_argument("--workflow", required=True, choices=sorted(matrix.WORKFLOWS))
    s.set_defaults(fn=cmd_matrix_add)
    s = mx.add_parser("set")
    s.add_argument("case_id")
    s.add_argument("status", choices=matrix.STATUSES + [x.lower() for x in matrix.STATUSES])
    s.add_argument("--actual")
    s.add_argument("--evidence")
    s.add_argument("--defect")
    s.add_argument("--job")
    s.add_argument("--at")
    s.add_argument("--version")
    s.add_argument("--baseline", help="approved baseline reference (required for PASS)")
    s.add_argument("--expected")
    s.set_defaults(fn=cmd_matrix_set)
    s = mx.add_parser("list")
    s.add_argument("--status")
    s.add_argument("--template")
    s.set_defaults(fn=cmd_matrix_list)
    s = mx.add_parser("check")
    s.set_defaults(fn=cmd_matrix_check)
    s = mx.add_parser("coverage")
    s.set_defaults(fn=cmd_matrix_coverage)

    s = sub.add_parser("log", help="add a line to today's work journal")
    s.add_argument("text", nargs="+")
    s.add_argument("--kind", default="note", choices=progress.KINDS)
    s.add_argument("--ref", action="append", default=[])
    s.set_defaults(fn=cmd_log)
    s = sub.add_parser("snapshot", help="record today's metrics (idempotent per day)")
    s.add_argument("--date")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_snapshot)
    s = sub.add_parser("dash", help="terminal dashboard")
    s.add_argument("--ascii", action="store_true")
    s.add_argument("--no-color", action="store_true")
    s.add_argument("--width", type=int)
    s.add_argument("--date")
    s.set_defaults(fn=cmd_dash)
    s = sub.add_parser("standup", help="markdown standup from the journal and snapshots")
    s.add_argument("--date")
    s.add_argument("--save", action="store_true")
    s.set_defaults(fn=cmd_standup)
    s = sub.add_parser("today", help="snapshot + dashboard + standup draft")
    s.add_argument("--ascii", action="store_true")
    s.add_argument("--no-color", action="store_true")
    s.add_argument("--save", action="store_true", help="also write reports/standup-YYYYMMDD.md")
    s.set_defaults(fn=cmd_today)

    w = sub.add_parser("ws", help="workspace").add_subparsers(dest="wscmd", required=True)
    s = w.add_parser("show")
    s.set_defaults(fn=cmd_ws_show)
    s = w.add_parser("init")
    s.add_argument("dir")
    s.add_argument("--name", required=True)
    s.add_argument("--deadline", required=True)
    s.add_argument("--target", type=int, default=0)
    s.set_defaults(fn=cmd_ws_init)

    s = sub.add_parser("sync", help="sealed zip transfer between laptop, jumpbox and CloudPC")
    s.add_argument("action", choices=["pack", "verify", "plan", "apply"])
    s.add_argument("zip", nargs="?")
    s.add_argument("dest", nargs="?")
    s.add_argument("--out")
    s.add_argument("--repo")
    s.set_defaults(fn=cmd_sync)

    op = sub.add_parser("ops", help="read-only operational helpers").add_subparsers(dest="opcmd", required=True)
    s = op.add_parser("logscan", help="known failure signatures in Liberty logs")
    s.add_argument("paths", nargs="+")
    s.add_argument("--since")
    s.add_argument("--pattern", action="append", default=[], metavar="NAME=REGEX")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_ops_logscan)
    s = op.add_parser("reconcile", help="PFISH Input -> Archive -> Output by file stem")
    s.add_argument("--input")
    s.add_argument("--archive")
    s.add_argument("--output")
    s.add_argument("--glob", default="*")
    s.add_argument("--key", help="regex with one group that extracts the matching key from a file stem")
    s.add_argument("--stale", type=int, default=30, help="minutes before a waiting input counts as stuck")
    s.add_argument("--all", action="store_true")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_ops_reconcile)

    s = sub.add_parser("tools", help="self-describing helper scripts in tools/")
    s.add_argument("action", choices=["list", "info", "run", "new"])
    s.add_argument("name", nargs="?")
    s.add_argument("args", nargs=argparse.REMAINDER)
    s.add_argument("--lang", default="py")
    s.add_argument("--description")
    s.set_defaults(fn=cmd_tools)

    s = sub.add_parser("flow", help="named workflows (what make and just run): list, guide, NAME KEY=VALUE")
    s.add_argument("name", nargs="?", help="flow name, or list, or guide")
    s.add_argument("assign", nargs="*", help="KEY=VALUE parameters (guide: a flow name)")
    s.add_argument("--dry-run", action="store_true", help="print the commands without running them")
    s.add_argument("--write", action="store_true", help="export: write Makefile/justfile at the repo root")
    s.set_defaults(fn=cmd_flow)

    tm = sub.add_parser("timings", help="per-document and per-job timings from logs, job history or output "
                        "folders; slow vs fast job (read-only)").add_subparsers(dest="tmcmd", required=True)

    def _tm_common(x):
        x.add_argument("paths", nargs="+", help="log files/folders, job-history CSV(s), or output/archive folders")
        x.add_argument("--source", choices=["auto", "logs", "csv", "files"], default="auto")
        x.add_argument("--since", help="ignore events before this time (ISO, as written in the evidence)")
        x.add_argument("--until", help="ignore events after this time")
        x.add_argument("--deploys", help="CSV of publish/deploy windows: start,end,label (or time,label)")
        x.add_argument("--out", help="new folder for documents.csv, jobs.csv, report.md (never overwritten)")
        for k in ("job", "doc", "template", "start", "end"):
            x.add_argument(f"--{k}-regex", help=f"logs: regex whose group 1 is the {k}" if k in ("job", "doc", "template")
                           else f"logs: regex marking a {k} line")
        for k in ("job", "doc", "template", "start", "end"):
            x.add_argument(f"--{k}-col", help=f"csv: column holding the {k} (auto-detected by name)")

    s = tm.add_parser("jobs", help="per-job table: docs, wall time, docs/min, p50/p95/max per document, max gap, "
                      "deploy overlaps")
    _tm_common(s)
    s.set_defaults(fn=cmd_timings_jobs)
    s = tm.add_parser("compare", help="slow job vs fast job, per template, with inferred hints (H1 to H5)")
    _tm_common(s)
    s.add_argument("--slow", required=True, help="job ID of the slow run")
    s.add_argument("--fast", required=True, help="job ID of a normal run, same template family and size if possible")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_timings_compare)

    s = sub.add_parser("selftest", help="run the unittest suite from the repo's tests/ folder")
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(fn=cmd_selftest)

    s = sub.add_parser("gate", help="100-document gate (rehearsal by default, --real for real exports)")
    s.add_argument("--real", action="store_true")
    s.add_argument("--count", type=int, default=100)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--inject", type=int, default=21)
    s.add_argument("--sample")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_gate)
