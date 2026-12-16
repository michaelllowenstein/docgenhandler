"""Record the toolchain so every report says which tools produced it."""
from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

TOOLS = {
    # name: (command, required)
    "java": (["java", "-version"], False),
    "javac": (["javac", "-version"], False),
    "pdfinfo": (["pdfinfo", "-v"], False),
    "pdftotext": (["pdftotext", "-v"], False),
    "pdftoppm": (["pdftoppm", "-v"], False),
    "pdffonts": (["pdffonts", "-v"], False),
    "xmllint": (["xmllint", "--version"], False),
    "xsltproc": (["xsltproc", "--version"], False),
    "git": (["git", "--version"], False),
    # PostScript conversion for pf verify (CORE-670): gs on Linux, gswin64c on Windows
    "gs": (["gs", "--version"], False),
    "gswin64c": (["gswin64c", "--version"], False),
}


def _first_line(cmd: list[str]) -> str | None:
    if shutil.which(cmd[0]) is None:
        return None
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    lines = [ln for ln in (proc.stdout + proc.stderr).splitlines()
             if ln.strip() and not ln.startswith("Picked up ")]
    return lines[0].strip() if lines else ""


def _os_release() -> str | None:
    try:
        text = Path("/etc/os-release").read_text()
    except OSError:
        return None
    m = re.search(r'^PRETTY_NAME="?([^"\n]*)', text, re.M)
    return m.group(1) if m else None


def _fonts() -> dict:
    if shutil.which("fc-list") is None:
        return {"count": None, "sha256": None}
    out = subprocess.run(["fc-list", "--format", "%{file}\n"], capture_output=True, text=True).stdout
    files = sorted(set(out.splitlines()))
    return {"count": len(files), "sha256": hashlib.sha256("\n".join(files).encode()).hexdigest()}


def _toolkit_commit() -> str | None:
    root = Path(__file__).resolve().parent.parent
    if shutil.which("git") is None or not (root / ".git").exists():
        return None
    proc = subprocess.run(["git", "-C", str(root), "describe", "--always", "--dirty"],
                          capture_output=True, text=True)
    return proc.stdout.strip() or None


def collect() -> dict:
    py_mods = {}
    for mod in ("lxml", "PIL", "pypdf"):   # pypdf: PDF compare and pf words without Poppler
        try:
            py_mods[mod] = getattr(__import__(mod), "__version__", "present")
        except ImportError:
            py_mods[mod] = None
    try:
        proc_version = Path("/proc/version").read_text()
    except OSError:
        proc_version = ""
    return {
        "python": sys.version.split()[0],
        "python_modules": py_mods,
        "platform": platform.platform(),
        "os": _os_release(),
        "wsl": "microsoft" in proc_version.lower(),
        "locale": os.environ.get("LANG"),
        "tz": os.environ.get("TZ"),
        "tools": {name: _first_line(cmd) for name, (cmd, _) in TOOLS.items()},
        "fonts": _fonts(),
        "toolkit_commit": _toolkit_commit(),
    }


def missing_required(env: dict) -> list[str]:
    missing = [n for n, (_, req) in TOOLS.items() if req and env["tools"].get(n) is None]
    if env["python_modules"].get("lxml") is None:
        missing.append("python3-lxml")
    return missing
