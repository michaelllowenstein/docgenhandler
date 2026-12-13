"""A small tool registry in the spirit of `tk`: self-describing scripts in tools/.

Each script starts with header comments that are the single source of truth:

  # @name: pfish-peek
  # @description: List the newest files in the PFISH Input, Archive and Output folders
  # @usage: pfish-peek ROOT [--n 10]
  # @when: before and after a coordinated batch run
  # @tags: batch,pfish
  # @platform: any | windows | posix

Python tools run with the same interpreter as dgh, so they work on the jumpbox, the CloudPC
and WSL alike. PowerShell tools run with pwsh or powershell.exe, shell tools with bash.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .workspace import REPO

TOOLS_DIR = REPO / "tools"
HEADER = re.compile(r"^\s*(?:#|//|--|REM)\s*@(\w+):\s*(.*)$")
RUNNERS = {".py": lambda p: [sys.executable, str(p)],
           ".ps1": lambda p: [shutil.which("pwsh") or shutil.which("powershell") or "powershell", "-NoProfile",
                              "-ExecutionPolicy", "Bypass", "-File", str(p)],
           ".sh": lambda p: [shutil.which("bash") or "bash", str(p)]}
TEMPLATES = {
    ".py": '#!/usr/bin/env python3\n# @name: {name}\n# @description: {desc}\n# @usage: {name} ARGS\n# @when: \n'
           '# @tags: \n# @platform: any\n"""{desc}"""\nimport sys\n\n\ndef main(argv: list[str]) -> int:\n'
           '    print("todo", argv)\n    return 0\n\n\nif __name__ == "__main__":\n    sys.exit(main(sys.argv[1:]))\n',
    ".ps1": '# @name: {name}\n# @description: {desc}\n# @usage: {name} ARGS\n# @when: \n# @tags: \n# @platform: windows\n'
            'param([Parameter(ValueFromRemainingArguments=$true)] $Rest)\n$ErrorActionPreference = "Stop"\n'
            'Write-Output "todo $Rest"\n',
    ".sh": '#!/usr/bin/env bash\n# @name: {name}\n# @description: {desc}\n# @usage: {name} ARGS\n# @when: \n# @tags: \n'
           '# @platform: posix\nset -euo pipefail\necho "todo $*"\n',
}


def describe(path: Path) -> dict:
    meta = {"name": path.stem, "file": path.name, "description": "", "usage": "", "when": "", "tags": "",
            "platform": "any"}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines()[:30]:
        m = HEADER.match(line)
        if m:
            meta[m.group(1).lower()] = m.group(2).strip()
    meta["tags"] = [t.strip() for t in meta["tags"].split(",") if t.strip()] if isinstance(meta["tags"], str) else meta["tags"]
    return meta


def tools(root: Path = TOOLS_DIR) -> list[dict]:
    if not root.exists():
        return []
    return [describe(p) for p in sorted(root.iterdir()) if p.suffix in RUNNERS and p.is_file()]


def find(name: str, root: Path = TOOLS_DIR) -> Path:
    for t in tools(root):
        if t["name"] == name or t["file"] == name:
            return root / t["file"]
    raise KeyError(f"no tool named {name!r}; see `dgh tools list`")


def run(name: str, args: list[str], root: Path = TOOLS_DIR) -> int:
    p = find(name, root)
    meta = describe(p)
    if meta["platform"] == "windows" and os.name != "nt" and not shutil.which("pwsh"):
        raise RuntimeError(f"{name} is a Windows tool and no pwsh is installed here")
    return subprocess.call(RUNNERS[p.suffix](p) + list(args))


def new(name: str, lang: str, desc: str, root: Path = TOOLS_DIR) -> Path:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,40}", name):
        raise ValueError("tool names are lower-case letters, digits and dashes")
    ext = "." + lang.lstrip(".")
    if ext not in TEMPLATES:
        raise ValueError(f"lang must be one of {', '.join(t.lstrip('.') for t in TEMPLATES)}")
    root.mkdir(parents=True, exist_ok=True)
    p = root / f"{name}{ext}"
    if p.exists():
        raise FileExistsError(p)
    p.write_text(TEMPLATES[ext].format(name=name, desc=desc), encoding="utf-8")
    return p
