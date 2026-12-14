"""Check implementations. Every check is read-only against the target.

Each function takes (check, ctx) and returns a Result. A check never raises: an unexpected
exception becomes status "error" in the runner. Status meanings:
  pass   the condition holds
  warn   a soft condition failed (e.g. certificate expiring soon) or severity = "warn"
  fail   the check ran and the condition does not hold
  error  the check could not run (missing tool, bad input, permission denied)
  skip   a dependency did not pass
"""
from __future__ import annotations

import datetime as dt
import fnmatch
import os
import re
import shutil
import socket
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .config import Check

SECRET_RE = re.compile(r"(?i)\b(password|passwd|pwd|secret|token|apikey|api_key)\b(\s*[=:]\s*)(\S+)")
WRITE_SQL = re.compile(r"(?i)\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|"
                       r"exec|execute|sp_\w+|xp_\w+|into|backup|restore|dbcc|shutdown|kill|bulk)\b")


@dataclass
class Result:
    id: str
    status: str
    summary: str
    evidence: dict = field(default_factory=dict)
    duration_ms: int = 0


@dataclass
class Context:
    ca_file: str = ""
    env: dict = field(default_factory=lambda: dict(os.environ))
    now: float = field(default_factory=time.time)


def redact(text: str) -> str:
    return SECRET_RE.sub(lambda m: m.group(1) + m.group(2) + "***", text)


def _clip(text: str, n: int = 2000) -> str:
    text = redact(text)
    return text if len(text) <= n else text[:n] + f"... [{len(text) - n} more chars]"


def _bad(check: Check, summary: str, evidence: dict) -> Result:
    return Result(check.id, "warn" if check.severity == "warn" else "fail", summary, evidence)


def _match(value: str, pattern: str | None, expect: str | None) -> tuple[bool, str, str]:
    """Apply pattern (first group, or whole match) then expect (regex, full match)."""
    found = value
    if pattern:
        m = re.search(pattern, value, re.M)
        if not m:
            return False, "", f"pattern {pattern!r} not found"
        found = m.group(1) if m.groups() else m.group(0)
    if expect is not None and not re.fullmatch(expect, found.strip()):
        return False, found.strip(), f"found {found.strip()!r}, expected /{expect}/"
    return True, found.strip(), ""


# -- network --------------------------------------------------------------------------------

def _resolve(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return sorted({i[4][0] for i in infos}) # type: ignore


def check_dns(c: Check, ctx: Context) -> Result:
    p = c.params
    try:
        addrs = _resolve(p["host"])
    except socket.gaierror as e:
        return _bad(c, f"{p['host']} does not resolve: {e.strerror}", {"host": p["host"]})
    ev = {"host": p["host"], "addresses": addrs}
    if "expect" in p:
        want = sorted(set(p["expect"] if isinstance(p["expect"], list) else [p["expect"]]))
        ev["expected"] = want
        if not set(want) & set(addrs):
            return _bad(c, f"{p['host']} -> {', '.join(addrs)}; expected {', '.join(want)}", ev)
    if "same_as" in p:
        try:
            other = _resolve(p["same_as"])
        except socket.gaierror as e:
            return Result(c.id, "error", f"{p['same_as']} does not resolve: {e.strerror}", ev)
        ev["same_as"] = {p["same_as"]: other}
        if not set(other) & set(addrs):
            return _bad(c, f"{p['host']} ({', '.join(addrs)}) does not share an address with "
                           f"{p['same_as']} ({', '.join(other)})", ev)
    return Result(c.id, "pass", f"{p['host']} -> {', '.join(addrs)}", ev)


def check_tcp(c: Check, ctx: Context) -> Result:
    host, port = c.params["host"], int(c.params["port"])
    t0 = time.monotonic()
    if c.params.get("expect_closed"):
        try:
            with socket.create_connection((host, port), timeout=c.timeout):
                return _bad(c, f"{host}:{port} is still accepting connections (expected retired)",
                            {"host": host, "port": port})
        except OSError as e:
            return Result(c.id, "pass", f"{host}:{port} closed as expected ({e.strerror or e})",
                          {"host": host, "port": port, "closed": True})
    try:
        with socket.create_connection((host, port), timeout=c.timeout) as s:
            peer = s.getpeername()[0]
    except socket.timeout:
        return _bad(c, f"{host}:{port} timed out after {c.timeout:g}s (filtered or VPN down?)",
                    {"host": host, "port": port})
    except OSError as e:
        return _bad(c, f"{host}:{port} {e.strerror or e}", {"host": host, "port": port})
    ms = int((time.monotonic() - t0) * 1000)
    return Result(c.id, "pass", f"{host}:{port} open ({ms} ms)",
                  {"host": host, "port": port, "peer": peer, "connect_ms": ms})


def _decode_der(der: bytes) -> dict:
    """Decode a certificate without trusting it (for reporting only)."""
    pem = ssl.DER_cert_to_PEM_cert(der)
    with tempfile.NamedTemporaryFile("w", suffix=".pem", delete=False) as f:
        f.write(pem)
        name = f.name
    try:
        return ssl._ssl._test_decode_cert(name)  # CPython helper; stable since 3.x, read-only # type: ignore
    finally:
        os.unlink(name)


def _names(cert: dict) -> list[str]:
    out = [v for k, v in cert.get("subjectAltName", ()) if k in ("DNS", "IP Address")]
    for rdn in cert.get("subject", ()):
        for k, v in rdn:
            if k == "commonName" and v not in out:
                out.append(v)
    return out


def check_tls(c: Check, ctx: Context) -> Result:
    p = c.params
    host, port = p["host"], int(p.get("port", 443))
    sni = p.get("server_name", host)
    verify = bool(p.get("verify", True))
    warn_days = int(p.get("warn_days", 30))
    ev: dict = {"host": host, "port": port, "server_name": sni, "verify": verify}
    verified, verify_error = False, ""
    if verify:
        vctx = ssl.create_default_context(cafile=ctx.ca_file or None)
        try:
            with socket.create_connection((host, port), timeout=c.timeout) as raw, \
                    vctx.wrap_socket(raw, server_hostname=sni) as s:
                verified = True
        except ssl.SSLCertVerificationError as e:
            verify_error = e.verify_message or str(e)
        except (ssl.SSLError, OSError) as e:
            return _bad(c, f"TLS handshake with {host}:{port} failed: {e}", ev)
    nctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    nctx.check_hostname = False
    nctx.verify_mode = ssl.CERT_NONE
    try:
        with socket.create_connection((host, port), timeout=c.timeout) as raw, \
                nctx.wrap_socket(raw, server_hostname=sni) as s:
            der = s.getpeercert(binary_form=True)
            ev["protocol"], ev["cipher"] = s.version(), s.cipher()[0] # type: ignore
    except (ssl.SSLError, OSError) as e:
        return _bad(c, f"TLS handshake with {host}:{port} failed: {e}", ev)
    cert = _decode_der(der) # type: ignore
    not_after = dt.datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=dt.timezone.utc)
    days = int((not_after.timestamp() - ctx.now) // 86400)
    names = _names(cert)
    issuer = ", ".join(f"{k}={v}" for rdn in cert.get("issuer", ()) for k, v in rdn)
    ev.update({"names": names, "issuer": issuer, "not_after": not_after.date().isoformat(),
               "days_left": days, "verified": verified})
    if verify_error:
        ev["verify_error"] = verify_error
    problems = []
    if days < 0:
        return _bad(c, f"certificate expired {-days} days ago ({ev['not_after']})", ev)
    if verify and not verified:
        problems.append(f"not trusted: {verify_error} (set [audit] ca_file to the corporate CA bundle)")
    for want in p.get("expect_names", []):
        if not any(fnmatch.fnmatch(want.lower(), n.lower()) for n in names):
            problems.append(f"{want} not in certificate names")
    if problems:
        return _bad(c, "; ".join(problems), ev)
    if days < warn_days:
        return Result(c.id, "warn", f"certificate expires in {days} days ({ev['not_after']})", ev)
    return Result(c.id, "pass", f"{ev['protocol']}, expires {ev['not_after']} ({days} days), "
                                f"{'trusted' if verified else 'not verified'}", ev)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def check_http(c: Check, ctx: Context) -> Result:
    p = c.params
    url = p["url"]
    want = p.get("expect_status", [200])
    want = want if isinstance(want, list) else [want]
    sctx = ssl.create_default_context(cafile=ctx.ca_file or None)
    if not p.get("verify", True):
        sctx.check_hostname, sctx.verify_mode = False, ssl.CERT_NONE
    opener = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler(context=sctx),
                                         urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, method="GET", headers={"User-Agent": "dgh-audit/1"})
    t0 = time.monotonic()
    try:
        resp = opener.open(req, timeout=c.timeout)
        status, headers, body = resp.status, resp.headers, resp.read(65536)
    except urllib.error.HTTPError as e:
        status, headers, body = e.code, e.headers, e.read(65536) if e.fp else b""
    except (urllib.error.URLError, OSError) as e:
        reason = getattr(e, "reason", e)
        return _bad(c, f"GET {url} failed: {reason}", {"url": url})
    ms = int((time.monotonic() - t0) * 1000)
    ev = {"url": url, "status": status, "elapsed_ms": ms}
    if status in (301, 302, 303, 307, 308):
        ev["location"] = headers.get("Location", "")
    for h in p.get("capture_headers", ["Server", "X-Powered-By"]):
        if headers.get(h):
            ev.setdefault("headers", {})[h] = headers.get(h)
    if status not in want:
        return _bad(c, f"GET {url} -> {status}, expected {want}", ev)
    if "contains" in p:
        text = body.decode("utf-8", "replace")
        if not re.search(p["contains"], text):
            return _bad(c, f"GET {url} -> {status} but body lacks /{p['contains']}/", ev)
    return Result(c.id, "pass", f"GET {url} -> {status} ({ms} ms)", ev)


# -- host evidence ----------------------------------------------------------------------------

def check_file(c: Check, ctx: Context) -> Result:
    p = c.params
    path = Path(p["path"])
    try:
        text = path.read_text("utf-8", errors="replace")
    except FileNotFoundError:
        return _bad(c, f"{path} not found (is the share mounted?)", {"path": str(path)})
    except OSError as e:
        return Result(c.id, "error", f"{path}: {e.strerror}", {"path": str(path)})
    ok, found, why = _match(text, p.get("pattern"), p.get("expect"))
    ev = {"path": str(path), "value": found}
    if not ok:
        return _bad(c, f"{path}: {why}", ev)
    return Result(c.id, "pass", f"{path.name}: {found[:120]}", ev)


def _run(argv: list[str], timeout: float, env: dict | None = None) -> tuple[int, str]:
    if not shutil.which(argv[0]) and not Path(argv[0]).is_file():
        raise FileNotFoundError(argv[0])
    cp = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, env=env,
                        stdin=subprocess.DEVNULL)
    return cp.returncode, (cp.stdout or "") + (cp.stderr or "")


def check_command(c: Check, ctx: Context) -> Result:
    p = c.params
    argv = p["argv"]
    shown = [redact(a) for a in argv]          # evidence never carries a secret passed on argv
    ok_codes = p.get("ok_codes", [0])
    try:
        rc, out = _run(argv, c.timeout)
    except FileNotFoundError:
        return Result(c.id, "error", f"{argv[0]} is not installed or not on PATH", {"argv": shown})
    except subprocess.TimeoutExpired:
        return _bad(c, f"{' '.join(shown)} timed out after {c.timeout:g}s", {"argv": shown})
    ev = {"argv": shown, "exit_code": rc, "output": _clip(out)}
    if rc not in ok_codes:
        return _bad(c, f"{argv[0]} exited {rc}", ev)
    ok, found, why = _match(out, p.get("pattern"), p.get("expect"))
    ev["value"] = found[:500]
    if not ok:
        return _bad(c, why, ev)
    return Result(c.id, "pass", found[:120] or f"{argv[0]} exited {rc}", ev)


def readonly_sql(query: str) -> str:
    """Refuse anything that is not a single SELECT/WITH statement. Returns the reason or ''."""
    q = re.sub(r"--[^\n]*|/\*.*?\*/", " ", query, flags=re.S).strip().rstrip(";").strip()
    if ";" in q:
        return "only one statement is allowed"
    if not re.match(r"(?i)^(select|with)\b", q):
        return "query must start with SELECT or WITH"
    strip = re.sub(r"'(?:[^']|'')*'", "''", q)   # ignore words inside string literals
    m = WRITE_SQL.search(strip)
    if m:
        return f"keyword {m.group(1).upper()} is not allowed in a read-only audit"
    return ""


def check_sql(c: Check, ctx: Context) -> Result:
    p = c.params
    why = readonly_sql(p["query"])
    if why:
        return Result(c.id, "error", f"refused: {why}", {"query": p["query"]})
    host, port = p["host"], int(p.get("port", 1433))
    tool = p.get("tool", "sqlcmd")
    ev = {"server": f"{host},{port}", "database": p.get("database", ""), "query": p["query"],
          "tool": tool}
    if tool != "sqlcmd":
        return Result(c.id, "error", f"tool {tool!r} not supported (use sqlcmd)", ev)
    argv = ["sqlcmd", "-S", f"tcp:{host},{port}", "-K", "ReadOnly", "-l", str(int(c.timeout)),
            "-b", "-h", "-1", "-W", "-s", "|", "-Q", "SET NOCOUNT ON; " + p["query"]]
    if p.get("database"):
        argv += ["-d", p["database"]]
    enc = str(p.get("encrypt", "mandatory")).lower()
    if enc not in ("strict", "mandatory", "optional"):
        return Result(c.id, "error", "encrypt must be strict, mandatory or optional", ev)
    argv += [f"-N{enc[0]}"]
    if p.get("trust_server_certificate", False):
        argv += ["-C"]
    env = dict(ctx.env)
    if p.get("trusted"):
        argv += ["-E"]
        ev["auth"] = "integrated (Kerberos ticket from kinit)"
    else:
        ue, pe = p.get("user_env", "DGP_SQL_USER"), p.get("password_env", "DGP_SQL_PASSWORD")
        if not env.get(ue) or not env.get(pe):
            return Result(c.id, "error", f"set {ue} and {pe} in the environment (not in the config)",
                          {**ev, "auth": f"env {ue}/{pe}"})
        argv += ["-U", env[ue]]
        env["SQLCMDPASSWORD"] = env[pe]      # sqlcmd reads this; never on the command line
        ev["auth"] = f"env {ue}/{pe}"
    try:
        rc, out = _run(argv, c.timeout + 5, env)
    except FileNotFoundError:
        return Result(c.id, "error", "sqlcmd not installed (see docs/ENV_AUDIT.md: mssql-tools18)", ev)
    except subprocess.TimeoutExpired:
        return _bad(c, f"query timed out after {c.timeout + 5:g}s", ev)
    ev["exit_code"], ev["output"] = rc, _clip(out.strip(), 1500)
    if rc != 0:
        first = next((ln for ln in out.splitlines() if ln.strip()), f"exit {rc}")
        return _bad(c, f"sqlcmd: {redact(first)[:200]}", ev)
    ok, found, why = _match(out.strip(), p.get("pattern"), p.get("expect"))
    ev["value"] = found[:500]
    if not ok:
        return _bad(c, why, ev)
    return Result(c.id, "pass", (found.splitlines() or [""])[0][:120] or "query ran", ev)


def _files(root: Path, pattern: str, recursive: bool) -> list[Path]:
    it = root.rglob(pattern) if recursive else root.glob(pattern)
    return [f for f in it if f.is_file()]


def check_dir(c: Check, ctx: Context) -> Result:
    p = c.params
    root = Path(p["path"])
    ev: dict = {"path": str(root)}
    if not root.exists():
        return _bad(c, f"{root} not found (is the share mounted? see docs/ENV_AUDIT.md)", ev)
    if not root.is_dir():
        return _bad(c, f"{root} is not a directory", ev)
    try:
        files = _files(root, p.get("glob", "*"), bool(p.get("recursive", False)))
    except PermissionError as e:
        return _bad(c, f"{root}: permission denied ({e.filename})", ev)
    ev["files"] = len(files)
    ev["readable"] = os.access(root, os.R_OK | os.X_OK)
    newest = max(files, key=lambda f: f.stat().st_mtime, default=None)
    if newest:
        age_h = (ctx.now - newest.stat().st_mtime) / 3600
        ev["newest"] = {"name": newest.name, "age_hours": round(age_h, 1),
                        "modified": dt.datetime.fromtimestamp(newest.stat().st_mtime).isoformat(timespec="seconds")}
    if len(files) < int(p.get("min_files", 0)):
        return _bad(c, f"{root}: {len(files)} files matching {p.get('glob', '*')}, "
                       f"expected at least {p['min_files']}", ev)
    if "max_age_hours" in p:
        if not newest:
            return _bad(c, f"{root}: no files matching {p.get('glob', '*')}", ev)
        if ev["newest"]["age_hours"] > float(p["max_age_hours"]):
            return _bad(c, f"{root}: newest file {newest.name} is {ev['newest']['age_hours']} h old "
                           f"(limit {p['max_age_hours']} h)", ev)
    tail = f", newest {newest.name} ({ev['newest']['age_hours']} h)" if newest else ""
    return Result(c.id, "pass", f"{root}: {len(files)} files{tail}", ev)


def check_log(c: Check, ctx: Context) -> Result:
    """Freshness plus pattern counts over the tail of the newest matching log."""
    p = c.params
    root = Path(p["path"])
    ev: dict = {"path": str(root), "glob": p.get("glob", "*.log")}
    if not root.is_dir():
        return _bad(c, f"{root} not found (is the log share mounted?)", ev)
    try:
        files = _files(root, p.get("glob", "*.log"), False)
    except PermissionError as e:
        return _bad(c, f"{root}: permission denied ({e.filename})", ev)
    if not files:
        return _bad(c, f"{root}: no logs matching {ev['glob']}", ev)
    newest = max(files, key=lambda f: f.stat().st_mtime)
    age_h = round((ctx.now - newest.stat().st_mtime) / 3600, 1)
    size = newest.stat().st_size
    tail_bytes = int(p.get("tail_kb", 512)) * 1024
    with newest.open("rb") as f:
        f.seek(max(0, size - tail_bytes))
        text = f.read().decode("utf-8", "replace")
    ev.update({"newest": newest.name, "age_hours": age_h, "bytes": size,
               "scanned_bytes": min(size, tail_bytes)})
    problems = []
    if "max_age_hours" in p and age_h > float(p["max_age_hours"]):
        problems.append(f"newest log {newest.name} is {age_h} h old (limit {p['max_age_hours']} h)")
    counts = {}
    for pat in p.get("patterns", []):
        hits = [ln for ln in text.splitlines() if re.search(pat["regex"], ln)]
        counts[pat["name"]] = len(hits)
        limit = pat.get("max")
        if limit is not None and len(hits) > int(limit):
            problems.append(f"{pat['name']}: {len(hits)} matching line{'s' if len(hits) != 1 else ''} (limit {limit})")
            ev.setdefault("samples", {})[pat["name"]] = [_clip(h, 300) for h in hits[-3:]]
    ev["counts"] = counts
    if problems:
        return _bad(c, "; ".join(problems), ev)
    shown = ", ".join(f"{k}={v}" for k, v in counts.items())
    return Result(c.id, "pass", f"{newest.name} ({age_h} h old){', ' + shown if shown else ''}", ev)


RUNNERS = {
    "dns": check_dns, "tcp": check_tcp, "tls": check_tls, "http": check_http, "file": check_file,
    "command": check_command, "sql": check_sql, "dir": check_dir, "log": check_log,
}
