"""Release manifest: detect a partially updated or mixed checkout.

`RELEASE.json` at the repo root lists the SHA-256 of every code file in the release (package,
launchers, scripts, Makefile, justfile, tests). `dgh doctor` compares the working tree with it, so
an update that only half-landed (for example an unzip that answered "no" to overwriting) shows
up as a list of files that still hold the older content, instead of as a confusing error later.
Engagement files (workspace.toml, preflight.toml, mapping, tracker ...) are recorded separately as
"defaults": they are yours to edit, so a difference there is reported as information, not an error.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
import subprocess
from pathlib import Path

from . import __version__

MANIFEST = "RELEASE.json"
CODE_PREFIXES = ("docgenhandler/", "bin/", "scripts/", "tests/", "tools/")
CODE_FILES = ("Makefile", "justfile", "dgh.cmd", "dgh.ps1", "pyproject.toml")


def _code(rel: str) -> bool:
    return (rel.startswith(CODE_PREFIXES) or rel in CODE_FILES) and "__pycache__" not in rel


def _sha(p: Path) -> str:
    # normalise line endings so a CRLF checkout on Windows matches the LF release
    return hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def _default(rel: str) -> bool:
    return rel.startswith("engagements/") and "/journal/" not in rel and "/samples/raw/" not in rel


def build(repo: Path, files: list[str] | None = None) -> dict:
    """Manifest for the tracked files (git ls-files), or for an explicit list of relative paths."""
    commit = ""
    if files is None:
        out = subprocess.run(["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, check=True).stdout
        files = [f for f in out.decode().split("\0") if f]
        commit = subprocess.run(["git", "-C", str(repo), "rev-parse", "--short", "HEAD"], capture_output=True,
                                text=True).stdout.strip()
    files = sorted(f for f in files if (repo / f).is_file())
    return {"version": __version__, "based_on_commit": commit,
            "files": {f: _sha(repo / f) for f in files if _code(f)},
            "executable": [f for f in files if _code(f) and (repo / f).stat().st_mode & stat.S_IXUSR],
            "defaults": {f: _sha(repo / f) for f in files if _default(f)}}


def check(repo: Path) -> dict:
    """{'version', 'missing', 'differs', 'edited'} or {'error': ...} when there is no manifest.
    missing/differs are code files (a problem); edited are engagement files changed from the shipped
    defaults (normal once you work in the engagement, but it explains config-dependent behaviour)."""
    p = repo / MANIFEST
    if not p.exists():
        return {"error": f"no {MANIFEST} (a development checkout, or a release older than 1.1.0)"}
    m = json.loads(p.read_text(encoding="utf-8"))
    missing, differs = [], []
    for rel, sha in m["files"].items():
        f = repo / rel
        if not f.exists():
            missing.append(rel)
        elif _sha(f) != sha:
            differs.append(rel)
    # POSIX only: launchers that lost their exec bit (copied through Windows, or a zip tool)
    noexec = [] if os.name == "nt" else [
        rel for rel in m.get("executable", [])
        if (repo / rel).is_file() and not (repo / rel).stat().st_mode & stat.S_IXUSR]
    edited = [rel for rel, sha in m.get("defaults", {}).items()
              if not (repo / rel).exists() or _sha(repo / rel) != sha]
    return {"version": m.get("version"), "missing": missing, "differs": differs, "edited": edited,
            "noexec": noexec}


def _print_edited(r: dict) -> None:
    if r.get("noexec"):
        print(f"Note: {len(r['noexec'])} launcher(s) are not executable: {' '.join(r['noexec'])}")
        print("  fix: chmod +x bin/dgh scripts/*.sh tools/*.sh   (make and just use `bash bin/dgh`, so they still work)")
    if r.get("edited"):
        print(f"Note: {len(r['edited'])} engagement file(s) differ from the {r['version']} defaults "
              "(fine if you edited them on purpose):")
        for f in r["edited"][:15]:
            print(f"  {f}")


def main(argv: list[str] | None = None) -> int:
    """`python -m docgenhandler.release [--after-failure]`: standalone tree check (works even when cli.py
    is stale). With --after-failure (used by make/just when a dgh call failed) it always exits 2, so
    the original failure is never masked."""
    import sys
    args = sys.argv[1:] if argv is None else argv
    after = "--after-failure" in args
    repo = Path(__file__).resolve().parent.parent
    if "--write" in args:  # maintainer step before packaging a release: commit everything first
        m = build(repo)
        (repo / MANIFEST).write_text(json.dumps(m, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        print(f"wrote {MANIFEST}: release {m['version']}, {len(m['files'])} files")
        return 0
    r = check(repo)
    if "error" in r:
        print(f"release check: {r['error']}")
        return 2 if after else 1
    if r["missing"] or r["differs"]:
        print(f"This checkout does NOT match release {r['version']}: {len(r['differs'])} file(s) still hold "
              f"other content, {len(r['missing'])} missing. Likely a partial update (an unzip that did not overwrite).")
        for f in (r["missing"] + r["differs"])[:20]:
            print(f"  {f}")
        print("Fix (keeps your engagement edits): bash scripts/update-in-place.sh <release zip>   "
              "or re-extract with overwrite (unzip -o / Expand-Archive -Force), then run: dgh doctor")
        return 2 if after else 1
    _print_edited(r)
    if after:
        print(f"(The checkout matches release {r['version']}, so the failure above is not a partial update. "
              "Run: dgh doctor)")
        return 2
    print(f"This checkout matches release {r['version']}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
