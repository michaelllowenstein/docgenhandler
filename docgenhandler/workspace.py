"""Engagement workspace: one TOML file that tells every `dgh` command where things live.

A workspace is a folder (default: engagements/aaalife) holding workspace.toml plus the
client-specific rules, schemas, tracker CSVs, Jira exports and the progress journal.
Resolution order for the workspace folder:
  1. --ws PATH on the command line
  2. DGH_WORKSPACE environment variable
  3. the nearest folder (cwd upwards) containing workspace.toml
  4. <repo>/engagements/aaalife
All relative paths inside workspace.toml are relative to the workspace folder, so the
same repository works unchanged on a laptop, the jumpbox and the CloudPC.
"""
from __future__ import annotations

import datetime as dt
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DEFAULT_WS = REPO / "engagements" / "aaalife"
FILE = "workspace.toml"

PATH_KEYS = {
    "rules": "rules.toml",
    "preflight": "preflight.toml",
    "xsd": "",
    "mapping": "",
    "tracker": "tracker",
    "matrix": "tracker/validation-matrix.csv",
    "doclist": "",
    "baseline": "corpus/baseline",
    "candidate": "corpus/candidate",
    "reports": "reports",
    "journal": "journal",
    "audit": "",
}


@dataclass
class Gate:
    order: int
    key: str
    title: str
    depends: list[str] = field(default_factory=list)
    due: str = ""


@dataclass
class Workspace:
    root: Path
    name: str = "workspace"
    deadline: dt.date | None = None
    start: dt.date | None = None
    target_templates: int = 0
    epic: str = ""
    team: list[str] = field(default_factory=list)
    paths: dict[str, Path] = field(default_factory=dict)
    jira: list[Path] = field(default_factory=list)
    gates: list[Gate] = field(default_factory=list)
    raw: dict = field(default_factory=dict)

    def path(self, key: str) -> Path | None:
        p = self.paths.get(key)
        return p if p and str(p) not in ("", ".") else None

    def require(self, key: str) -> Path:
        p = self.path(key)
        if p is None:
            raise ValueError(f"workspace.toml [paths] has no '{key}' entry ({self.root / FILE})")
        return p

    def days_left(self, today: dt.date | None = None) -> int | None:
        if not self.deadline:
            return None
        return (self.deadline - (today or dt.date.today())).days

    def business_days_left(self, today: dt.date | None = None) -> int | None:
        if not self.deadline:
            return None
        d, n = (today or dt.date.today()), 0
        while d < self.deadline:
            d += dt.timedelta(days=1)
            if d.weekday() < 5:
                n += 1
        return n


def _date(v) -> dt.date | None:
    if not v:
        return None
    if isinstance(v, dt.date):
        return v
    return dt.date.fromisoformat(str(v))


def find(start: Path | None = None) -> Path:
    env = os.environ.get("DGH_WORKSPACE")
    if env:
        return Path(env).expanduser().resolve()
    here = (start or Path.cwd()).resolve()
    for d in (here, *here.parents):
        if (d / FILE).is_file():
            return d
    return DEFAULT_WS


def load(root: Path | str | None = None) -> Workspace:
    root = Path(root).expanduser().resolve() if root else find()
    f = root / FILE
    data = tomllib.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    w = data.get("workspace", {})
    ws = Workspace(root=root, raw=data,
                   name=w.get("name", root.name),
                   deadline=_date(w.get("deadline")),
                   start=_date(w.get("start")),
                   target_templates=int(w.get("target_templates", 0) or 0),
                   epic=w.get("epic", ""),
                   team=list(w.get("team", [])))
    p = data.get("paths", {})
    unknown = set(p) - set(PATH_KEYS) - {"jira"}
    if unknown:
        raise ValueError(f"{f}: unknown [paths] keys: {', '.join(sorted(unknown))}")
    for key, default in PATH_KEYS.items():
        v = p.get(key, default)
        ws.paths[key] = (root / v) if v else Path("")
    ws.jira = [root / j for j in p.get("jira", [])]
    for i, g in enumerate(data.get("gate", []), 1):
        ws.gates.append(Gate(order=int(g.get("order", i)), key=g["key"], title=g.get("title", ""),
                             depends=list(g.get("depends", [])), due=str(g.get("due", ""))))
    ws.gates.sort(key=lambda g: g.order)
    return ws


TEMPLATE = '''# docgenhandler workspace. Paths are relative to this folder.
[workspace]
name = "{name}"
deadline = "{deadline}"
start = "{start}"
target_templates = {target}
epic = ""
team = []

[paths]
rules = "rules.toml"
preflight = "preflight.toml"
xsd = ""
mapping = ""
tracker = "tracker"
matrix = "tracker/validation-matrix.csv"
doclist = ""
baseline = "corpus/baseline"
candidate = "corpus/candidate"
reports = "reports"
journal = "journal"
audit = ""
jira = []
'''


def init(root: Path, name: str, deadline: str, target: int) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    f = root / FILE
    if f.exists():
        raise FileExistsError(f"{f} exists")
    f.write_text(TEMPLATE.format(name=name, deadline=deadline, start=dt.date.today().isoformat(),
                                 target=target), encoding="utf-8")
    for d in ("tracker", "journal", "reports", "corpus"):
        (root / d).mkdir(exist_ok=True)
    from . import matrix
    mx = root / "tracker" / "validation-matrix.csv"
    if not mx.exists():
        mx.write_text(",".join(matrix.COLS) + "\n", encoding="utf-8")
    return f
