"""Terminal dashboard: progress and impact of each day's work, with charts drawn in text.

Works in Windows Terminal, PowerShell 7, conhost (VT enabled at start), WSL and any ANSI
terminal. --ascii swaps block characters for plain ones when a console font lacks them;
--no-color (or NO_COLOR) removes colour. Nothing here writes files.
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import sys
from collections import Counter

from . import jira as jira_mod, matrix, progress, tracker
from .workspace import Workspace


class Pen:
    def __init__(self, color: bool, ascii_only: bool):
        self.color = color
        self.full = "#" if ascii_only else "█"
        self.half = "=" if ascii_only else "▌"
        self.empty = "." if ascii_only else "·"
        self.spark = " .:-=+*#" if ascii_only else " ▁▂▃▄▅▆▇█"
        self.hr = "-" if ascii_only else "─"
        self.zero = "=0" if ascii_only else "±0"

    def c(self, text: str, code: str) -> str:
        return f"\x1b[{code}m{text}\x1b[0m" if self.color else text

    def bold(self, t): return self.c(t, "1")
    def dim(self, t): return self.c(t, "2")
    def green(self, t): return self.c(t, "32")
    def red(self, t): return self.c(t, "31")
    def yellow(self, t): return self.c(t, "33")
    def blue(self, t): return self.c(t, "36")


def enable_vt() -> None:
    if os.name == "nt":
        os.system("")   # turns on VT processing in conhost


def _can_draw_blocks() -> bool:
    enc = (getattr(sys.stdout, "encoding", None) or "ascii").lower()
    try:
        "█▁·─".encode(enc)
        return True
    except (UnicodeEncodeError, LookupError):
        return False


def bar(pen: Pen, parts: list[tuple[int, str]], total: int, width: int) -> str:
    """Stacked bar; parts are (value, colour code)."""
    if total <= 0:
        return pen.dim(pen.empty * width)
    out, used = "", 0
    for value, code in parts:
        n = round(width * value / total)
        n = min(n, width - used)
        out += pen.c(pen.full * n, code)
        used += n
    return out + pen.dim(pen.empty * (width - used))


def hbars(pen: Pen, items: list[tuple[str, int]], width: int, code: str = "36") -> list[str]:
    if not items:
        return [pen.dim("  (none)")]
    lw = max(len(k) for k, _ in items)
    mx = max(v for _, v in items) or 1
    return [f"  {k:<{lw}} {pen.c(pen.full * max(1 if v else 0, round(width * v / mx)), code)} {v}" for k, v in items]


def sparkline(pen: Pen, values: list[float], width: int) -> str:
    if not values:
        return ""
    vals = values[-width:]
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1
    return "".join(pen.spark[1 + int((v - lo) / span * (len(pen.spark) - 2))] for v in vals)


def burnup(pen: Pen, snaps: list[dict], ws: Workspace, height: int = 8, width: int = 48) -> list[str]:
    """Templates passing per day against the straight line from start to target at the deadline."""
    target = ws.target_templates
    if not snaps or not target or not ws.deadline:
        return [pen.dim("  burn-up appears after the first `dgh snapshot` with a target and deadline set")]
    start = ws.start or dt.date.fromisoformat(snaps[0]["date"])
    days = max((ws.deadline - start).days, 1)
    cols = min(width, days + 1)
    grid = [[" "] * cols for _ in range(height)]

    def col(d: dt.date) -> int:
        return max(0, min(cols - 1, round((d - start).days / days * (cols - 1))))

    def row(v: float) -> int:
        return max(0, min(height - 1, height - 1 - round(v / target * (height - 1))))
    for c in range(cols):
        ideal = target * c / max(cols - 1, 1)
        grid[row(ideal)][c] = pen.dim(pen.empty)
    for s in snaps:
        d = dt.date.fromisoformat(s["date"])
        if d < start:
            continue
        v = progress._int(s.get("templates_passed"))
        c, r = col(d), row(v)
        for rr in range(r, height):
            grid[rr][c] = pen.green(pen.full)
    today_c = col(dt.date.today())
    lines = []
    for i, g in enumerate(grid):
        label = f"{round(target * (height - 1 - i) / (height - 1)):>4} "
        lines.append("  " + pen.dim(label) + "".join(g))
    axis = [" "] * cols
    axis[0] = "|"
    axis[-1] = "|"
    if 0 < today_c < cols - 1:
        axis[today_c] = "^"
    lines.append("  " + " " * 5 + pen.dim("".join(axis)))
    left, right = start.isoformat(), ws.deadline.isoformat()
    lines.append("  " + " " * 5 + pen.dim(left.ljust(max(cols - len(right), len(left) + 1)) + right + "   ^ today"))
    return lines


def render(ws: Workspace, color: bool = True, ascii_only: bool | None = None, width: int | None = None,
           today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    if ascii_only is None:
        ascii_only = not _can_draw_blocks()
    pen = Pen(color and not os.environ.get("NO_COLOR"), ascii_only)
    cols = width or min(shutil.get_terminal_size((100, 40)).columns, 110)
    bw = max(cols - 40, 20)
    hr = pen.dim(pen.hr * (cols - 2))
    out: list[str] = []

    m = progress.measure(ws, today)
    dd = progress.delta(ws, today)
    d = dd["delta"]
    snaps = progress.snapshots(ws)

    def sgn(v: int, good_up: bool = True) -> str:
        if v == 0:
            return pen.dim(pen.zero)
        s = f"+{v}" if v > 0 else str(v)
        return pen.green(s) if (v > 0) == good_up else pen.red(s)

    # header
    left = m["days_left"]
    clock = ""
    if left != "":
        tone = pen.red if left <= 10 else pen.yellow if left <= 20 else pen.green
        clock = tone(f"{left} days") + pen.dim(f" ({m['business_days_left']} business) to {ws.deadline.isoformat()}")
    out += [pen.bold(f" {ws.name}"), f" {today.strftime('%a %d %b %Y')}   {clock}", hr]

    # KPI tiles
    target = m["target"] or m["templates_touched"]
    tiles = [
        ("templates passing", f"{m['templates_passed']}/{target}", sgn(d["templates_passed"])),
        ("cases executed", f"{m['cases'] - m['cases_pending']}/{m['cases']}", sgn(d["cases"] - d["cases_pending"])),
        ("client defects open", str(m["defects_open"]), sgn(d["defects_open"], good_up=False)),
        ("jira done", f"{m['jira_done']}/{m['jira_issues']}", sgn(d["jira_done"])),
        ("blocked cases", str(m["cases_blocked"]), sgn(d["cases_blocked"], good_up=False)),
    ]
    out.append(" " + "   ".join(f"{pen.bold(v)} {pen.dim(k)} {s}" for k, v, s in tiles))
    out.append(pen.dim(f"  change since {dd['since'] or 'first snapshot'}"))
    out.append(hr)

    # template coverage bar
    untouched = max(target - m["templates_touched"], 0)
    out.append(pen.bold(" Template coverage"))
    out.append("  " + bar(pen, [(m["templates_passed"], "32"), (m["templates_failed"], "31"),
                                (m["templates_blocked"], "33"), (m["templates_pending"], "36")], target, bw))
    out.append("  " + "  ".join([pen.green(f"PASS {m['templates_passed']}"), pen.red(f"FAIL {m['templates_failed']}"),
                                 pen.yellow(f"BLOCKED {m['templates_blocked']}"), pen.blue(f"PENDING {m['templates_pending']}"),
                                 pen.dim(f"not started {untouched}")]))
    if ws.deadline and target and m["business_days_left"]:
        need = max(target - m["templates_passed"], 0) / max(m["business_days_left"], 1)
        out.append(pen.dim(f"  required pace: {need:.1f} templates per business day to reach {target}"))
    out.append("")
    out.append(pen.bold(" Burn-up (templates passing vs straight line to target)"))
    out += burnup(pen, snaps, ws, width=min(bw + 10, 60))
    if len(snaps) >= 2:
        out.append("  cases run  " + sparkline(pen, [progress._int(s["cases"]) - progress._int(s["cases_pending"])
                                                     for s in snaps], 40)
                   + "   open defects  " + sparkline(pen, [progress._int(s["defects_open"]) for s in snaps], 20))
    out.append(hr)

    # defects and jira
    defects = progress.client_defects(ws)
    open_d = [x for x in defects if x.get("status") in tracker.DEFECT_OPEN]
    out.append(pen.bold(" Client defects open by root cause") + pen.dim("  (rehearsal rows excluded)"))
    out += hbars(pen, Counter(x.get("root_cause", "other") for x in open_d).most_common(8), bw // 2, "31")
    jrows = jira_mod.read([p for p in ws.jira if p.exists()]) if ws.jira else []
    if jrows:
        s = jira_mod.summarize(jrows, today, watch=[g.key for g in ws.gates[:1]])
        out.append("")
        out.append(pen.bold(" Jira") + pen.dim(f"  ({', '.join(p.name for p in ws.jira if p.exists())})"))
        out += hbars(pen, [(k, v) for k, v in s["by_bucket"].items()], bw // 2, "36")
        clusters = [(p, len(k)) for p, k in s["defect_clusters"].items()][:5]
        if clusters:
            out.append(pen.dim("  defect clusters by parent: ") + ", ".join(f"{p.split(' - ')[0][:28]} x{n}" for p, n in clusters))
        if s["overdue"]:
            out.append(pen.red("  overdue: ") + ", ".join(f"{o['key']} ({o['days']}d)" for o in s["overdue"][:6]))
        if s["unassigned_open"]:
            out.append(pen.yellow(f"  unassigned and open: {len(s['unassigned_open'])} ")
                       + pen.dim(", ".join(s["unassigned_open"][:10]) + (" ..." if len(s["unassigned_open"]) > 10 else "")))
        if ws.gates:
            g = jira_mod.gates(jrows, ws.gates)
            out.append("")
            out.append(pen.bold(" Gates in order"))
            for x in g:
                mark = pen.green("done") if x["done"] else (pen.yellow(x["status"]) if x["status"] != "not in export"
                                                            else pen.dim(x["status"]))
                blk = pen.red(f"  blocked by {', '.join(x['blocked_by'])}") if x["blocked_by"] else ""
                out.append(f"  {x['order']:>2}. {x['key']:<9} {x['title'][:44]:<44} {mark}{blk}")
    out.append(hr)

    # today's impact
    out.append(pen.bold(" Today's impact"))
    evs = progress.events(ws, today, today)
    if evs:
        kc = Counter(e["kind"] for e in evs)
        out.append("  " + ", ".join(f"{n} {k}" for k, n in kc.most_common()))
        for e in evs[-8:]:
            ref = pen.dim(f" [{', '.join(e['refs'])}]") if e["refs"] else ""
            tone = pen.red if e["kind"] == "blocker" else pen.green if e["kind"] == "fix" else (lambda x: x)
            out.append(f"  {e['ts'][11:16]} {tone(e['kind']):<8} {e['text'][:cols - 26]}{ref}")
    else:
        out.append(pen.dim("  nothing logged today: `dgh log \"text\" --kind fix --ref CORE-731`"))
    moves = [(k, v) for k, v in d.items() if v and k not in ("events",)]
    if moves:
        out.append("  " + pen.dim("moved: ") + ", ".join(f"{k} {sgn(v, not k.startswith(('defects_open', 'cases_fail', 'cases_blocked', 'jira_open', 'jira_overdue', 'jira_unassigned', 'templates_failed', 'templates_blocked')))}"
                                                     for k, v in moves[:10]))
    out.append(hr)

    # next actions
    out.append(pen.bold(" Next"))
    nxt = []
    if not snaps or snaps[-1]["date"] != today.isoformat():
        nxt.append("take today's snapshot: dgh snapshot")
    if m["cases_pending"]:
        nxt.append(f"{m['cases_pending']} matrix case(s) PENDING: dgh matrix list --status PENDING")
    if m["cases_fail"]:
        nxt.append(f"{m['cases_fail']} FAIL case(s): confirm each has a defect and a retest plan")
    if m["cases_blocked"]:
        nxt.append(f"{m['cases_blocked']} BLOCKED case(s): name the owner of each prerequisite")
    if not m["cases"]:
        nxt.append("no client cases recorded yet: dgh matrix add --template ... --workflow interactive")
    out += [f"  - {x}" for x in nxt] or [pen.dim("  - nothing flagged")]
    return "\n".join(out) + "\n"
