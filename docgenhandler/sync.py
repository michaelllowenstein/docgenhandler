"""Move the repository between the laptop, the jumpbox and the CloudPC.

Use git when the machines can reach the remote. When they cannot (jumpbox without GitHub,
copy over an RDP drive or an approved share), use a sealed zip:

  dgh sync pack  --out D:\\xfer\\dgh-20261214.zip   tracked files + MANIFEST.json (SHA-256 each)
  dgh sync verify D:\\xfer\\dgh-20261214.zip         re-hash everything inside the zip
  dgh sync plan   D:\\xfer\\dgh-20261214.zip C:\\work\\docgenhandler   what would change (dry run)
  dgh sync apply  D:\\xfer\\dgh-20261214.zip C:\\work\\docgenhandler   apply it

apply never deletes local files (it lists local-only files instead) and merges the two
journal files instead of overwriting them: events.jsonl is a union of lines and
snapshots.csv a union of rows by date (the incoming row wins for the same date), so work
logged on both machines on the same day survives the round trip.
"""
from __future__ import annotations

import csv
import datetime as dt
import fnmatch
import hashlib
import io
import json
import platform
import subprocess
import zipfile
from pathlib import Path, PurePosixPath

from . import __version__

EXCLUDE = [".git/*", "*/__pycache__/*", "__pycache__/*", "*.pyc", ".venv/*", "venv/*", "*.egg-info/*",
           "*/reports/*", "*/corpus/*", "*/runs/*", "*/samples/raw/*", "dist/*", "build/*", ".pytest_cache/*",
           "*.tmp", ".env", "*.env", "*secret*", "*.pfx", "*.pem", "*.key"]
MERGE_LINES = ("events.jsonl",)
MERGE_BY_DATE = ("snapshots.csv",)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _excluded(rel: str, extra: list[str]) -> bool:
    return any(fnmatch.fnmatch(rel, pat) for pat in EXCLUDE + extra)


def tracked_files(repo: Path, extra_exclude: list[str] | None = None) -> list[str]:
    extra = extra_exclude or []
    files: list[str] = []
    if (repo / ".git").exists():
        try:
            out = subprocess.run(["git", "-C", str(repo), "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
                                 capture_output=True, check=True, timeout=60).stdout
            files = [f for f in out.decode("utf-8").split("\0") if f]
        except (OSError, subprocess.SubprocessError):
            files = []
    if not files:
        files = [p.relative_to(repo).as_posix() for p in repo.rglob("*") if p.is_file()]
    return sorted(f for f in files if (repo / f).is_file() and not _excluded(f, extra))


def _commit(repo: Path) -> str | None:
    try:
        return subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True,
                              text=True, timeout=10).stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def pack(repo: Path, out: Path, extra_exclude: list[str] | None = None) -> dict:
    if out.exists():
        raise FileExistsError(f"{out} exists")
    files = tracked_files(repo, extra_exclude)
    manifest = {"schema": "docgenhandler.sync/1", "version": __version__, "commit": _commit(repo),
                "created": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                "host": platform.node(), "files": {}}
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for rel in files:
            data = (repo / rel).read_bytes()
            manifest["files"][rel] = {"sha256": _sha(data), "bytes": len(data)}
            z.writestr(rel, data)
        z.writestr("MANIFEST.json", json.dumps(manifest, indent=2))
    return {"files": len(files), "out": str(out), "commit": manifest["commit"]}


def _manifest(z: zipfile.ZipFile) -> dict:
    try:
        return json.loads(z.read("MANIFEST.json"))
    except KeyError as err:
        raise ValueError("not a docgenhandler sync zip (no MANIFEST.json)") from err


def verify(zpath: Path) -> list[str]:
    problems = []
    with zipfile.ZipFile(zpath) as z:
        m = _manifest(z)
        names = {n for n in z.namelist() if not n.endswith("/")} - {"MANIFEST.json"}
        for rel, meta in m["files"].items():
            if rel not in names:
                problems.append(f"missing in zip: {rel}")
            elif _sha(z.read(rel)) != meta["sha256"]:
                problems.append(f"hash mismatch: {rel}")
        for rel in sorted(names - set(m["files"])):
            problems.append(f"not in manifest: {rel}")
    return problems


def _safe(rel: str) -> str:
    p = PurePosixPath(rel)
    if p.is_absolute() or ".." in p.parts or (p.parts and ":" in p.parts[0]):
        raise ValueError(f"unsafe path in zip: {rel}")
    return rel


def _merge_lines(local: bytes, incoming: bytes) -> bytes:
    seen, out = set(), []
    for line in (local.decode("utf-8") + "\n" + incoming.decode("utf-8")).splitlines():
        if line.strip() and line not in seen:
            seen.add(line)
            out.append(line)
    try:
        out.sort(key=lambda ln: json.loads(ln).get("ts", ""))
    except (json.JSONDecodeError, AttributeError):
        pass
    return ("\n".join(out) + "\n").encode("utf-8")


def _merge_dates(local: bytes, incoming: bytes) -> bytes:
    def rows(b: bytes):
        r = list(csv.DictReader(io.StringIO(b.decode("utf-8"))))
        return r, (list(r[0].keys()) if r else [])
    lr, lc = rows(local)
    ir, ic = rows(incoming)
    by = {r["date"]: r for r in lr}
    by.update({r["date"]: r for r in ir})
    cols = ic or lc
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for k in sorted(by):
        w.writerow(by[k])
    return buf.getvalue().encode("utf-8")


def plan(zpath: Path, dest: Path) -> dict:
    with zipfile.ZipFile(zpath) as z:
        m = _manifest(z)
    res = {"new": [], "changed": [], "merge": [], "same": [], "local_only": [], "commit": m.get("commit"),
           "created": m.get("created"), "host": m.get("host")}
    for rel, meta in sorted(m["files"].items()):
        _safe(rel)
        p = dest / rel
        if not p.exists():
            res["new"].append(rel)
        elif _sha(p.read_bytes()) == meta["sha256"]:
            res["same"].append(rel)
        elif rel.endswith(MERGE_LINES + MERGE_BY_DATE):
            res["merge"].append(rel)
        else:
            res["changed"].append(rel)
    if dest.exists():
        local = set(tracked_files(dest))
        res["local_only"] = sorted(local - set(m["files"]))
    return res


def apply(zpath: Path, dest: Path) -> dict:
    problems = verify(zpath)
    if problems:
        raise ValueError("zip failed verification: " + "; ".join(problems[:5]))
    p = plan(zpath, dest)
    with zipfile.ZipFile(zpath) as z:
        for rel in p["new"] + p["changed"]:
            target = dest / _safe(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(z.read(rel))
        for rel in p["merge"]:
            target = dest / rel
            fn = _merge_lines if rel.endswith(MERGE_LINES) else _merge_dates
            target.write_bytes(fn(target.read_bytes(), z.read(rel)))
    return p
