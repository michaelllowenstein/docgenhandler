"""dgh: docgenhandler, the xPression 4.6 SP1 -> 23.4 SP1 migration toolkit.

Daily:      dgh dash | dgh today | dgh snapshot | dgh log TEXT | dgh standup | dgh sync ...
Evidence:   dgh matrix add|set|list|check|coverage   dgh jira summary   dgh defects check
Data prep:  dgh data synth|inject|scenarios|lab-*|score   dgh normalize   dgh pf mask|split|normalize
Analysis:   dgh pf validate|profile|profile-diff|infer-xsd|diff|verify|manifest|regress|explain
            dgh xml validate|diff   dgh xsl lint|run   dgh map scaffold|apply|coverage
Generation: dgh engine compose|parity   dgh design|author|compose|respond (CCM lab)
Migration:  dgh migrate plan   dgh inventory import   dgh compare   dgh gate   dgh tracker
Ops:        dgh audit plan|run|diff|demo   dgh ops logscan|reconcile   dgh tools list|run|new   dgh doctor
Watch:      dgh watch scan|run|status|ack|ticket   (continuous defect detection, read-only)
SOAP:       dgh soap contract|diff|check|logscan|fix|callers   (web-service contract drift 4.6 -> 23.x)

Exit codes everywhere: 0 pass, 1 findings, 2 usage/input/tool error.
Run `dgh COMMAND -h` for options. Workspace: --ws PATH, DGH_WORKSPACE, or engagements/aaalife.
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path

from . import __version__, commands, compare, config, doctor, inventory, normalize, tracker, xmlkit
from .ccm import author, batch, engine, model, respond
from .audit import config as audit_config, report as audit_report, runner as audit_runner


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False))


def cmd_doctor(a) -> int:
    env = doctor.collect()
    missing = doctor.missing_required(env)
    if a.json:
        _print({**env, "missing_required": missing})
    else:
        for name, value in env["tools"].items():
            print(f"{name:10} {value or 'MISSING'}")
        print(f"{'python':10} {env['python']}  modules: {env['python_modules']}")
        print(f"{'os':10} {env['os']}  wsl={env['wsl']}  fonts={env['fonts']['count']}")
        if missing:
            print("missing required: " + ", ".join(missing))
    # which code is actually running, and does the tree match the release it claims to be
    import docgenhandler
    from . import release, workspace
    pkg = Path(docgenhandler.__file__).resolve().parent
    print(f"{'dgh':10} {docgenhandler.__version__} from {pkg}")
    if pkg.parent != workspace.REPO:
        print(f"{'':10} WARNING: running a copy outside this repo; reinstall with: pip install -e {workspace.REPO}")
    rel = release.check(workspace.REPO)
    if "error" in rel:
        print(f"{'release':10} {rel['error']}")
    elif rel["missing"] or rel["differs"]:
        print(f"{'release':10} tree does NOT match release {rel['version']}: "
              f"{len(rel['differs'])} file(s) differ, {len(rel['missing'])} missing")
        for f in (rel["missing"] + rel["differs"])[:15]:
            print(f"{'':10}   {f}")
        print(f"{'':10} a partial update? re-extract with overwrite (unzip -o) or git pull, then rerun dgh doctor")
        return 2 if a.require else 1
    else:
        print(f"{'release':10} tree matches release {rel['version']}")
    if rel.get("noexec"):
        print(f"{'launchers':10} not executable: {' '.join(rel['noexec'])}  (fix: chmod +x bin/dgh scripts/*.sh tools/*.sh)")
    if rel.get("edited"):
        print(f"{'engagement':10} {len(rel['edited'])} file(s) differ from the {rel['version']} defaults "
              "(yours to edit; listed because results depend on them):")
        for f in rel["edited"][:15]:
            print(f"{'':10}   {f}")
    return 2 if (a.require and missing) else 0


def cmd_xml_validate(a) -> int:
    problems, files = [], []
    for f in a.files:   # a folder means every *.xml in it (recursively)
        files += sorted(Path(f).rglob("*.xml")) if Path(f).is_dir() else [Path(f)]
    if not files:
        raise ValueError(f"no .xml files in {', '.join(a.files)}")
    for f in files:
        problems += [p.as_dict() for p in xmlkit.validate(f, Path(a.xsd) if a.xsd else None)]
    _print({"files": len(files), "valid": not problems, "problems": problems})
    return 1 if problems else 0


def cmd_xml_diff(a) -> int:
    rules = config.load(Path(a.rules) if a.rules else None)
    template = a.template or rules.template_of(Path(a.baseline).name)
    result = xmlkit.diff_files(Path(a.baseline), Path(a.candidate), rules.xml_options(template))
    _print(result)
    return 0 if result["equal"] else 1


def cmd_xsl_lint(a) -> int:
    results = [xmlkit.lint_xsl(Path(f)) for f in a.files]
    errors = [p for r in results for p in r["problems"] if p["kind"] != "warning"]
    _print({"files": results, "errors": len(errors)})
    return 1 if errors else 0


def cmd_xsl_run(a) -> int:
    params = dict(p.split("=", 1) for p in a.param)
    messages = xmlkit.transform(Path(a.stylesheet), Path(a.input), Path(a.output), params)
    for m in messages:
        print(m, file=sys.stderr)
    return 0


def cmd_normalize(a) -> int:
    record = normalize.load_record(Path(a.record))
    fields = a.fields.split(",") if a.fields else None
    out = Path(a.output)
    if out.exists():
        raise FileExistsError(f"{out} exists")
    out.write_bytes(normalize.to_xml(record, a.root, fields, a.ns))
    return 0


def cmd_compare(a) -> int:
    rules = config.load(Path(a.rules) if a.rules else None)
    if a.no_raster:
        rules.raster_dpi = 0
    out = Path(a.out)
    if out.exists():
        raise FileExistsError(f"Report directory exists: {out}")
    report = compare.compare(Path(a.baseline), Path(a.candidate), rules, out / "artifacts")
    compare.write_report(report, out)
    print(compare.markdown(report))
    if report["errors"]:
        # name each document that could not be compared, so the cause is on screen, not only in parity.json
        for d in report["documents"]:
            if d.get("error"):
                print(f"dgh: compare error: {d['document']}: {d['error']}", file=sys.stderr)
        return 2
    return 0 if report["pass"] else 1


def cmd_inventory_import(a) -> int:
    rules = config.load(Path(a.rules) if a.rules else None)
    profile = inventory.load_profile(rules.inventory)
    result = inventory.analyze(inventory.read_rows(Path(a.csv)), profile)
    inventory.write_outputs(result, Path(a.out), a.csv)
    print((Path(a.out) / "profile.md").read_text(encoding="utf-8"))
    return 0


def _pairs(items: list[str], what: str) -> dict[str, str]:
    out = {}
    for item in items:
        key, sep, value = item.partition("=")
        if not sep:
            raise ValueError(f"{what} expects SECTION=VALUE, got {item!r}")
        out[key] = value
    return out


def cmd_design_lint(a) -> int:
    results = {f: model.lint(Path(f)) for f in a.files}
    _print(results)
    return 1 if any(results.values()) else 0


def cmd_design_inspect(a) -> int:
    _print(model.describe(model.load(Path(a.package))))
    return 0


def _render(draft, how: str) -> str:
    if how == "html":
        return engine.render_html(draft)
    if how == "xml":
        return engine.draft_bytes(draft).decode("utf-8")
    return engine.render_text(draft)


def cmd_design_preview(a) -> int:
    pkg = model.load(Path(a.package))
    choices = {k: [x for x in v.split(",") if x] for k, v in _pairs(a.choose, "--choose").items()} or None
    if choices is not None:   # untouched choice sections keep their defaults
        record = xmlkit.parse(Path(a.record))
        defaults = {s.id: engine.eligible(s, record)[:s.max] for s in pkg.sections if s.type == "choice"}
        choices = defaults | choices
    draft = engine.assemble(pkg, xmlkit.parse(Path(a.record)), choices, _pairs(a.edit, "--edit"))
    sys.stdout.write(_render(draft, a.format))
    routes = engine.routes(pkg, draft)
    if routes:
        print(f"review routes: {', '.join(routes)}", file=sys.stderr)
    return 0


def cmd_author_compile(a) -> int:
    author.compile_file(Path(a.source), Path(a.output))
    problems = model.lint(Path(a.output))
    if problems:
        _print(problems)
        return 1
    print(f"compiled {a.output}: {model.load(Path(a.output)).ref}")
    return 0


def cmd_compose(a) -> int:
    pkg = model.load(Path(a.package))
    result = batch.compose(pkg, batch.records_from(Path(a.records), a.id_field), Path(a.out),
                           tuple(f for f in a.formats.split(",") if f))
    _print(result)
    return 1 if result["rejected"] else 0


def cmd_respond(a) -> int:
    store = Path(a.store)
    actor = a.actor or getpass.getuser()
    if a.action == "new":
        case = respond.create(store, Path(a.args[0]), Path(a.args[1]), actor)
        _print(respond.show(case))
        return 0
    if a.action == "replay":
        _print(respond.replay(store, Path(a.package), Path(a.out), not a.all))
        return 0
    if not a.args:
        raise ValueError(f"respond {a.action} needs a CASE id")
    case_id, rest = a.args[0], a.args[1:]
    if a.action == "verify":
        problems = respond.verify(store / case_id)
        _print({"case": case_id, "ok": not problems, "problems": problems})
        return 1 if problems else 0
    case = respond.load(store, case_id)
    if a.action == "show":
        _print(respond.show(case))
    elif a.action == "preview":
        sys.stdout.write(_render(case.draft(), a.format))
    elif a.action == "choose":
        if len(rest) < 1:
            raise ValueError("respond choose CASE SECTION [OPTION ...]")
        respond.choose(case, rest[0], rest[1:], actor)
        _print(respond.show(respond.load(store, case_id)))
    elif a.action == "edit":
        if len(rest) != 1 or (a.text is None) == (a.file is None):
            raise ValueError("respond edit CASE SECTION with exactly one of --text or --file")
        text = a.text if a.text is not None else Path(a.file).read_text(encoding="utf-8")
        respond.edit(case, rest[0], text, actor)
        _print(respond.show(respond.load(store, case_id)))
    elif a.action == "submit":
        print(respond.submit(case, actor))
    elif a.action == "return":
        respond.return_case(case, actor, a.comment or "")
    elif a.action == "approve":
        respond.approve(case, actor)
    elif a.action == "cancel":
        respond.cancel(case, actor, a.comment or "")
    elif a.action == "issue":
        if not a.out:
            raise ValueError("respond issue needs --out RUN_DIR")
        _print(respond.issue(case, actor, Path(a.out)))
    return 0


def cmd_tracker_init(a) -> int:
    tracker.init(Path(a.dir), tracker.expand(a.templates))
    print(f"Created {a.dir}/inventory.csv and defects.csv")
    return 0


def cmd_tracker_status(a) -> int:
    result = tracker.run_status(Path(a.dir), [Path(r) for r in a.report], Path(a.out))
    print((Path(a.out) / "status.md").read_text(encoding="utf-8"))
    for p in result["defect_problems"]:
        print(f"register: {p}", file=sys.stderr)
    return 1 if result["defect_problems"] else 0


def cmd_defects_check(a) -> int:
    d = Path(a.dir)
    inv = d / "inventory.csv"
    ids = {r["template_id"] for r in tracker.read_csv(inv)} if inv.exists() else None
    problems = tracker.check_defects(tracker.read_csv(d / "defects.csv"), ids)
    for p in problems:
        print(p)
    print(f"{len(problems)} problem(s)")
    return 1 if problems else 0


def _vars(pairs: list[str]) -> dict[str, str]:
    out = {}
    for item in pairs or []:
        k, sep, v = item.partition("=")
        if not sep or not k:
            raise ValueError(f"--var expects NAME=VALUE, got {item!r}")
        out[k] = v
    return out


def cmd_audit_plan(a) -> int:
    cfg = audit_config.load(a.config, _vars(a.var))
    checks = audit_runner.select(cfg, a.only, a.skip)
    print(f"{cfg.name} ({cfg.environment or '-'}): {len(checks)} of {len(cfg.checks)} checks, read-only")
    for c in checks:
        target = c.params.get("host") or c.params.get("url") or c.params.get("path") or " ".join(c.params.get("argv", []))
        port = f":{c.params['port']}" if "port" in c.params else ""
        dep = f"  after {','.join(c.depends_on)}" if c.depends_on else ""
        print(f"  {c.id:<28} {c.type:<8} {str(target) + port:<52} {','.join(c.refs)}{dep}")
    return 0


def cmd_audit_run(a) -> int:
    import datetime as dt
    out = Path(a.out)
    if out.exists():
        raise ValueError(f"{out} exists; every audit run writes to a new folder")
    cfg = audit_config.load(a.config, _vars(a.var))
    checks = audit_runner.select(cfg, a.only, a.skip)
    if not checks:
        raise ValueError("no checks selected")
    started = dt.datetime.now(dt.timezone.utc).astimezone()

    def progress(c, r):
        if not a.quiet:
            print(f"  {audit_report.ICON[r.status]:<5} {c.id:<28} {r.summary}", file=sys.stderr, flush=True)

    results = audit_runner.run(cfg, checks, a.jobs, progress=progress)
    rep = audit_report.build(cfg, checks, results, started, __version__)
    audit_report.write(rep, out)
    c = rep["counts"]
    print(f"{audit_report.ICON[rep['overall']]}: " + ", ".join(f"{c[s]} {s}" for s in audit_report.ORDER if c.get(s))
          + f"  ->  {out / 'report.html'}")
    bad = {"fail", "error"} | ({"warn"} if a.strict else set())
    return 1 if any(r.status in bad for r in results) else 0


def cmd_audit_diff(a) -> int:
    old = json.loads(Path(a.old).read_text(encoding="utf-8"))
    new = json.loads(Path(a.new).read_text(encoding="utf-8"))
    d = audit_report.diff(old, new)
    if a.json:
        _print(d)
    else:
        print(f"{d['a']['audit']} {d['a']['started']}  ->  {d['b']['audit']} {d['b']['started']}")
        for ch in d["changes"]:
            print(f"  {ch['change']:<10} {ch['id']:<28} {ch.get('from')} -> {ch.get('to')}")
            for f, (x, y) in ch.get("fields", {}).items():
                print(f"             {f}: {x} -> {y}")
        print(f"{len(d['changes'])} change(s)")
    return 1 if any(ch["change"] in ("regressed", "removed") for ch in d["changes"]) else 0


def build() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dgh", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ws", help="workspace folder (default: DGH_WORKSPACE, nearest workspace.toml, engagements/aaalife)")
    p.add_argument("--version", action="version", version=f"docgenhandler {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("doctor")
    s.add_argument("--json", action="store_true")
    s.add_argument("--require", action="store_true", help="exit 2 if a required tool is missing")
    s.set_defaults(fn=cmd_doctor)

    xml = sub.add_parser("xml").add_subparsers(dest="xcmd", required=True)
    s = xml.add_parser("validate")
    s.add_argument("files", nargs="+")
    s.add_argument("--xsd")
    s.set_defaults(fn=cmd_xml_validate)
    s = xml.add_parser("diff")
    s.add_argument("baseline")
    s.add_argument("candidate")
    s.add_argument("--rules")
    s.add_argument("--template")
    s.set_defaults(fn=cmd_xml_diff)

    xsl = sub.add_parser("xsl").add_subparsers(dest="scmd", required=True)
    s = xsl.add_parser("lint")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_xsl_lint)
    s = xsl.add_parser("run")
    s.add_argument("stylesheet")
    s.add_argument("input")
    s.add_argument("output")
    s.add_argument("--param", action="append", default=[])
    s.set_defaults(fn=cmd_xsl_run)

    s = sub.add_parser("normalize", help="turn one flat record (.json object or one-row .csv) into XML")
    s.add_argument("record", help="a .json file holding one object, or a .csv file with one data row")
    s.add_argument("output", help="the .xml file to write")
    s.add_argument("--root", default="record")
    s.add_argument("--fields")
    s.add_argument("--ns")
    s.set_defaults(fn=cmd_normalize)

    s = sub.add_parser("compare")
    s.add_argument("baseline")
    s.add_argument("candidate")
    s.add_argument("--out", required=True)
    s.add_argument("--rules")
    s.add_argument("--no-raster", action="store_true")
    s.set_defaults(fn=cmd_compare)

    inv = sub.add_parser("inventory").add_subparsers(dest="icmd", required=True)
    s = inv.add_parser("import")
    s.add_argument("csv")
    s.add_argument("--out", required=True)
    s.add_argument("--rules")
    s.set_defaults(fn=cmd_inventory_import)

    de = sub.add_parser("design", help="template packages: lint, inspect, preview").add_subparsers(dest="dcmd", required=True)
    s = de.add_parser("lint")
    s.add_argument("files", nargs="+")
    s.set_defaults(fn=cmd_design_lint)
    s = de.add_parser("inspect")
    s.add_argument("package")
    s.set_defaults(fn=cmd_design_inspect)
    s = de.add_parser("preview")
    s.add_argument("package")
    s.add_argument("record")
    s.add_argument("--format", choices=["txt", "html", "xml"], default="txt")
    s.add_argument("--choose", action="append", default=[], metavar="SECTION=a,b")
    s.add_argument("--edit", action="append", default=[], metavar="SECTION=text")
    s.set_defaults(fn=cmd_design_preview)

    au = sub.add_parser("author", help="compile plain-text templates").add_subparsers(dest="acmd", required=True)
    s = au.add_parser("compile")
    s.add_argument("source")
    s.add_argument("output")
    s.set_defaults(fn=cmd_author_compile)

    s = sub.add_parser("compose", help="batch composition into an export tree")
    s.add_argument("package")
    s.add_argument("records")
    s.add_argument("--out", required=True)
    s.add_argument("--formats", default="txt,html,xml")
    s.add_argument("--id-field", default="id")
    s.set_defaults(fn=cmd_compose)

    s = sub.add_parser("respond", help="interactive cases with review and audit")
    s.add_argument("action", choices=["new", "show", "choose", "edit", "preview", "submit", "return", "approve",
                                      "issue", "cancel", "verify", "replay"])
    s.add_argument("args", nargs="*")
    s.add_argument("--store", required=True)
    s.add_argument("--actor")
    s.add_argument("--text")
    s.add_argument("--file")
    s.add_argument("--comment")
    s.add_argument("--out")
    s.add_argument("--package")
    s.add_argument("--format", choices=["txt", "html", "xml"], default="txt")
    s.add_argument("--all", action="store_true", help="replay every case, not only issued ones")
    s.set_defaults(fn=cmd_respond)

    au = sub.add_parser("audit", help="read-only environment audit").add_subparsers(dest="aucmd", required=True)
    for name in ("plan", "run"):
        s = au.add_parser(name)
        s.add_argument("config")
        s.add_argument("--only", action="append", help="check id, tag or Jira key (repeatable)")
        s.add_argument("--skip", action="append", help="check id, tag or Jira key (repeatable)")
        s.add_argument("--var", action="append", help="override a [vars] entry: NAME=VALUE")
        if name == "run":
            s.add_argument("--out", required=True)
            s.add_argument("--jobs", type=int)
            s.add_argument("--strict", action="store_true", help="warnings also exit 1")
            s.add_argument("--quiet", action="store_true")
        s.set_defaults(fn=cmd_audit_plan if name == "plan" else cmd_audit_run)
    s = au.add_parser("diff")
    s.add_argument("old")
    s.add_argument("new")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_audit_diff)
    s = au.add_parser("demo", help="offline demo: fixture server, two runs, diff")
    s.add_argument("out", nargs="?")
    s.set_defaults(fn=commands.cmd_audit_demo)

    tr = sub.add_parser("tracker").add_subparsers(dest="tcmd", required=True)
    s = tr.add_parser("init")
    s.add_argument("dir")
    s.add_argument("--templates", required=True)
    s.set_defaults(fn=cmd_tracker_init)
    s = tr.add_parser("status")
    s.add_argument("dir")
    s.add_argument("--report", action="append", required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_tracker_status)

    de = sub.add_parser("defects").add_subparsers(dest="dcmd", required=True)
    s = de.add_parser("check")
    s.add_argument("dir")
    s.set_defaults(fn=cmd_defects_check)
    commands.register(sub)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else list(argv)
    if not argv:
        # Bare `dgh`: show the command map instead of argparse's "the following arguments are
        # required: cmd". If you did type a command, a wrapper dropped it; say how to check.
        build().print_help()
        print("\ndgh: no command given. If you typed one, your shell's `dgh` did not pass it on: "
              "run `dghwhich` (PowerShell) or `type -a dgh` (zsh) to see which dgh ran.", file=sys.stderr)
        return 2
    args = build().parse_args(argv)
    try:
        return args.fn(args)
    except BrokenPipeError:  # `dgh ... | head` on WSL or Git Bash
        return 0
    except (OSError, ValueError, RuntimeError) as err:
        print(f"dgh: {type(err).__name__}: {err}", file=sys.stderr)
        return 2
    except Exception as err:  # lxml errors and the like
        print(f"dgh: {type(err).__name__}: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
