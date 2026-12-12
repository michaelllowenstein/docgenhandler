"""Audit configuration: a TOML file of [audit] settings, [vars] and [[check]] tables.

Secrets never live in the file. A check names environment variables (user_env, password_env)
and the runner reads them at run time; reports record only the variable names.
"""
from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

TYPES = {"dns", "tcp", "tls", "http", "file", "command", "sql", "dir", "log"}
REF_RE = re.compile(r"^[A-Z][A-Z0-9]+-\d+$")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")
VAR_RE = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")

# Parameters each type accepts beyond the common ones. Unknown keys are an error, so a typo
# cannot silently turn a check into a no-op.
COMMON = {"id", "type", "title", "refs", "tags", "depends_on", "timeout", "severity", "note"}
PARAMS = {
    "dns": {"host", "expect", "same_as"},
    "tcp": {"host", "port", "expect_closed"},
    "tls": {"host", "port", "server_name", "verify", "warn_days", "expect_names"},
    "http": {"url", "expect_status", "contains", "verify", "capture_headers"},
    "file": {"path", "pattern", "expect"},
    "command": {"argv", "pattern", "expect", "ok_codes"},
    "sql": {"host", "port", "database", "query", "pattern", "expect", "user_env", "password_env",
            "trusted", "tool", "encrypt", "trust_server_certificate"},
    "dir": {"path", "glob", "min_files", "max_age_hours", "recursive"},
    "log": {"path", "glob", "max_age_hours", "tail_kb", "patterns"},
}
REQUIRED = {
    "dns": {"host"}, "tcp": {"host", "port"}, "tls": {"host"}, "http": {"url"},
    "file": {"path"}, "command": {"argv"}, "sql": {"host", "query"}, "dir": {"path"},
    "log": {"path"},
}


class ConfigError(ValueError):
    pass


@dataclass
class Check:
    id: str
    type: str
    title: str
    params: dict
    refs: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    timeout: float = 5.0
    severity: str = "fail"          # fail | warn: what a failed condition counts as
    note: str = ""


@dataclass
class AuditConfig:
    name: str
    environment: str
    timeout: float
    jobs: int
    ca_file: str
    checks: list[Check]
    vars: dict[str, str]
    sha256: str
    path: str


def _subst(value, vars_: dict[str, str], where: str):
    if isinstance(value, str):
        def rep(m):
            k = m.group(1)
            if k not in vars_:
                raise ConfigError(f"{where}: ${{{k}}} is not defined in [vars] or --var")
            return str(vars_[k])
        return VAR_RE.sub(rep, value)
    if isinstance(value, list):
        return [_subst(v, vars_, where) for v in value]
    if isinstance(value, dict):
        return {k: _subst(v, vars_, where) for k, v in value.items()}
    return value


def load(path: str | Path, overrides: dict[str, str] | None = None) -> AuditConfig:
    p = Path(path)
    try:
        raw = p.read_bytes()
        data = tomllib.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"{p}: not found")
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise ConfigError(f"{p}: {e}")
    unknown_top = set(data) - {"audit", "vars", "check"}
    if unknown_top:
        raise ConfigError(f"{p}: unknown top-level keys {sorted(unknown_top)}")
    a = data.get("audit", {})
    vars_ = {k: str(v) for k, v in data.get("vars", {}).items()}
    vars_.update(overrides or {})
    timeout = float(a.get("timeout", 5))
    checks: list[Check] = []
    seen: set[str] = set()
    for n, c in enumerate(data.get("check", []), 1):
        where = f"{p}: check #{n}"
        cid = c.get("id", "")
        if not ID_RE.match(str(cid)):
            raise ConfigError(f"{where}: id must match {ID_RE.pattern}")
        where = f"{p}: check {cid}"
        if cid in seen:
            raise ConfigError(f"{where}: duplicate id")
        seen.add(cid)
        ctype = c.get("type")
        if ctype not in TYPES:
            raise ConfigError(f"{where}: type must be one of {sorted(TYPES)}")
        extra = set(c) - COMMON - PARAMS[ctype]
        if extra:
            raise ConfigError(f"{where}: unknown keys for type {ctype}: {sorted(extra)}")
        missing = REQUIRED[ctype] - set(c)
        if missing:
            raise ConfigError(f"{where}: missing {sorted(missing)}")
        refs = list(c.get("refs", []))
        bad = [r for r in refs if not REF_RE.match(r)]
        if bad:
            raise ConfigError(f"{where}: refs must look like ABC-123, got {bad}")
        sev = c.get("severity", "fail")
        if sev not in ("fail", "warn"):
            raise ConfigError(f"{where}: severity must be fail or warn")
        params = {k: v for k, v in c.items() if k in PARAMS[ctype]}
        params = _subst(params, vars_, where)
        if ctype == "command" and not (isinstance(params["argv"], list) and params["argv"]
                                        and all(isinstance(x, str) for x in params["argv"])):
            raise ConfigError(f"{where}: argv must be a non-empty list of strings (no shell)")
        if ctype in ("file", "command", "sql") and "pattern" in params:
            try:
                re.compile(params["pattern"])
            except re.error as e:
                raise ConfigError(f"{where}: pattern: {e}")
        if ctype == "log":
            for pat in params.get("patterns", []):
                if not {"name", "regex"} <= set(pat):
                    raise ConfigError(f"{where}: each pattern needs name and regex")
                try:
                    re.compile(pat["regex"])
                except re.error as e:
                    raise ConfigError(f"{where}: pattern {pat.get('name')}: {e}")
        checks.append(Check(
            id=cid, type=ctype, title=_subst(c.get("title", cid), vars_, where), params=params,
            refs=refs, tags=list(c.get("tags", [])), depends_on=list(c.get("depends_on", [])),
            timeout=float(c.get("timeout", timeout)), severity=sev, note=c.get("note", ""),
        ))
    ids = {c.id for c in checks}
    for c in checks:
        for d in c.depends_on:
            if d not in ids:
                raise ConfigError(f"{p}: check {c.id}: depends_on unknown check {d}")
    _no_cycles(checks, p)
    return AuditConfig(
        name=_subst(a.get("name", p.stem), vars_, str(p)),
        environment=_subst(a.get("environment", ""), vars_, str(p)),
        timeout=timeout, jobs=int(a.get("jobs", 8)),
        ca_file=_subst(a.get("ca_file", ""), vars_, str(p)),
        checks=checks, vars=vars_, sha256=hashlib.sha256(raw).hexdigest(), path=str(p),
    )


def _no_cycles(checks: list[Check], p: Path) -> None:
    deps = {c.id: c.depends_on for c in checks}
    state: dict[str, int] = {}

    def visit(n: str, chain: list[str]):
        if state.get(n) == 1:
            raise ConfigError(f"{p}: dependency cycle: {' -> '.join(chain + [n])}")
        if state.get(n) == 2:
            return
        state[n] = 1
        for d in deps[n]:
            visit(d, chain + [n])
        state[n] = 2

    for c in checks:
        visit(c.id, [])
