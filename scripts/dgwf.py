"""Workflow aliases for dgh: expand and run one alias, or print reminders.

The aliases themselves are defined in dgh-workflow-aliases.txt next to this file. The bash/zsh
loader (dgh-workflow-aliases.sh) and the PowerShell loader (dgh-workflow-aliases.ps1) both turn
every name in that file into a shell function that calls:

    python dgwf.py run NAME [ARGS ...]

Other entry points:
    python dgwf.py list [FILTER]     every alias, grouped by workflow (FILTER matches any field)
    python dgwf.py help NAME         the reminder for one alias
    python dgwf.py names             names only, one per line (used by the loaders)
    python dgwf.py markdown          the alias table for the commands guide

Exit codes: those of dgh (0 pass, 1 findings, 2 error). A missing argument prints the reminder
and exits 2. `NAME -h` prints the reminder and exits 0.
"""
from __future__ import annotations

import datetime
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("DGH_ROOT") or HERE.parent).resolve()
REGISTRY = HERE / "dgh-workflow-aliases.txt"
HELP_WORDS = {"-h", "--help", "-?", "/?", "help", "?"}
TOKEN = re.compile(r"\{(\d)(\?|:-([^{}]*))?\}")

WORKFLOW_TITLES = {
    "daily": "Daily rhythm (Part A, End of day)",
    "sync": "Moving state between WSL and the jumpbox",
    "environment": "DEV environment and toolkit health (A6, E1, CORE-709)",
    "case": "One template validation case (Part B, S1-S7; CORE-592, CORE-594, CORE-593)",
    "compare": "Comparing outputs (S5)",
    "preflight": "Input pre-flight and data defects (S2; CORE-764, CORE-770, CORE-789)",
    "testdata": "Synthetic test data",
    "batch": "Policy Print batch and scheduling (CORE-770, CORE-707)",
    "postbatch": "Post-batch and downstream delivery (CORE-710, CORE-670, CORE-671)",
    "performance": "Performance (CORE-714, DEV slowness)",
    "migrate": "Migrating 4.6 outputs and mappings (CORE-593, S3)",
    "gate": "Rehearsal gate and tracking (E2; CORE-709, CORE-714, CORE-789)",
    "ccmlab": "CCM authoring lab (practice, no Jira ticket)",
    "toolkit": "Toolkit",
}


class Alias:
    def __init__(self, line: str):
        f = line.split("|")
        if len(f) != 7:
            raise ValueError(f"{REGISTRY.name}: expected 7 fields separated by |, got {len(f)}: {line}")
        self.name, mn, self.args, self.runon, self.workflow, self.purpose, self.command = (x.strip() for x in f)
        self.min = int(mn)
        used = [int(m.group(1)) for m in TOKEN.finditer(self.command)]
        self.max = max(used) if used else 0

    def reminder(self) -> str:
        need = "no arguments" if self.min == 0 and self.max == 0 else (
            f"needs {self.min} argument{'s' if self.min != 1 else ''}"
            + (f", up to {self.max}" if self.max > self.min else ""))
        return "\n".join([
            f"{self.name} {self.args}".rstrip(),
            f"  {self.purpose}",
            f"  workflow: {WORKFLOW_TITLES.get(self.workflow, self.workflow)}",
            f"  run on:   {self.runon}    {need}; extra arguments go to dgh",
            f"  runs:     dgh {self.command.replace(' ;; ', '  ;  dgh ').replace(' && ', '  &&  dgh ')}",
        ])


def load() -> list[Alias]:
    out = []
    for raw in REGISTRY.read_text(encoding="utf-8").splitlines():
        if raw.strip() and not raw.lstrip().startswith("#"):
            out.append(Alias(raw))
    names = [a.name for a in out]
    dupes = {n for n in names if names.count(n) > 1}
    if dupes:
        raise ValueError(f"duplicate alias names: {sorted(dupes)}")
    for n in names:
        if not re.fullmatch(r"[a-z][a-z0-9]*", n):
            raise ValueError(f"alias {n!r} must be lower case letters and digits only")
    return out


def find_workspace() -> Path:
    if os.environ.get("DGH_WORKSPACE"):
        return Path(os.environ["DGH_WORKSPACE"])
    here = Path.cwd().resolve()
    for d in (here, *here.parents):
        if (d / "workspace.toml").is_file():
            return d
    return ROOT / "engagements" / "aaalife"


def expand(alias: Alias, args: list[str]) -> list[list[str]]:
    """Turn the command template and the user's arguments into dgh argv lists.
    Each item is [joiner, *argv]; joiner is '' for the first command, then ';;' or '&&'."""
    given = {i + 1: a for i, a in enumerate(args) if a != "-"}
    extra = args[alias.max:]
    macros = {
        "@TODAY@": datetime.date.today().isoformat(),
        "@HOME@": str(Path.home()),
        "@ROOT@": str(ROOT),
        "@WS@": str(find_workspace()),
    }

    def literal(text: str) -> str:
        for k, v in macros.items():
            text = text.replace(k, v)
        return text.replace("~", " ")

    def subst(tok: str) -> str | None:
        """Template literals get macros and ~ -> space; user arguments are passed through untouched."""
        out, pos = [], 0
        for m in TOKEN.finditer(tok):
            out.append(literal(tok[pos:m.start()]))
            pos = m.end()
            n = int(m.group(1))
            if n in given:
                out.append(given[n])
            elif m.group(2) == "?":
                return None
            else:
                out.append(literal(m.group(3) or ""))
        out.append(literal(tok[pos:]))
        return "".join(out)

    steps: list[list[str]] = []
    joiner = ""
    cur: list[str] = []
    for tok in alias.command.split():
        if tok in (";;", "&&"):
            steps.append([joiner, *cur])
            joiner, cur = tok, []
            continue
        v = subst(tok)
        if v is not None and v != "":
            cur.append(v)
    steps.append([joiner, *cur, *extra])
    return steps


def dgh_cmd() -> list[str]:
    return [sys.executable, "-m", "docgenhandler"]


def run(name: str, args: list[str]) -> int:
    aliases = {a.name: a for a in load()}
    if name not in aliases:
        print(f"no workflow alias named {name!r}; try: dghaliases", file=sys.stderr)
        return 2
    a = aliases[name]
    if args and args[0] in HELP_WORDS:
        print(a.reminder())
        return 0
    real = [x for x in args[: max(a.min, 0)]]
    if len(args) < a.min or any(x == "-" for x in real):
        print(f"{name}: missing argument(s)\n", file=sys.stderr)
        print(a.reminder(), file=sys.stderr)
        return 2
    if a.runon == "jumpbox" and os.name != "nt":
        print(f"note: {name} is a jumpbox step. Here, use masked or synthetic copies only; "
              "matrix and defects edits belong on the jumpbox.", file=sys.stderr)
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT) + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    worst = 0
    for step in expand(a, args):
        joiner, argv = step[0], step[1:]
        if joiner == "&&" and worst != 0:
            break
        print("+ dgh " + shlex.join(argv), file=sys.stderr)
        try:
            rc = subprocess.call(dgh_cmd() + argv, env=env)
        except KeyboardInterrupt:
            return 130
        worst = max(worst, rc)
    return worst


def listing(flt: str = "") -> int:
    aliases = load()
    flt = flt.lower()
    shown = 0
    for wf in dict.fromkeys(a.workflow for a in aliases):
        rows = [a for a in aliases if a.workflow == wf and (not flt or flt in "|".join(
            [a.name, a.args, a.runon, a.workflow, a.purpose, a.command, WORKFLOW_TITLES.get(wf, "")]).lower())]
        if not rows:
            continue
        print(f"\n{WORKFLOW_TITLES.get(wf, wf)}")
        width = max(len(r.name) for r in rows)
        for r in rows:
            where = "" if r.runon == "both" else f" [{r.runon}]"
            print(f"  {r.name:<{width}}  {r.args or '-'}{where}")
            print(f"  {'':<{width}}  {r.purpose}")
        shown += len(rows)
    print(f"\n{shown} alias(es). `NAME -h` shows one alias in full; `dghaliases WORD` filters.")
    return 0


def markdown() -> int:
    aliases = load()
    for wf in dict.fromkeys(a.workflow for a in aliases):
        print(f"\n#### {WORKFLOW_TITLES.get(wf, wf)}\n")
        print("| Alias | Arguments | Run on | Runs |")
        print("| --- | --- | --- | --- |")
        for a in (x for x in aliases if x.workflow == wf):
            runs = "dgh " + a.command.replace(" ;; ", " ; dgh ").replace(" && ", " && dgh ")
            print(f"| `{a.name}` | {(a.args or '').replace('|', '/') or 'none'} | {a.runon} | `{runs}` |")
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] in {"-h", "--help", "-?", "/?"}:
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "run" and rest:
        return run(rest[0], rest[1:])
    if cmd == "help" and rest:
        aliases = {a.name: a for a in load()}
        if rest[0] not in aliases:
            return listing(rest[0])
        print(aliases[rest[0]].reminder())
        return 0
    if cmd == "list":
        return listing(" ".join(rest))
    if cmd == "names":
        print("\n".join(a.name for a in load()))
        return 0
    if cmd == "markdown":
        return markdown()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
