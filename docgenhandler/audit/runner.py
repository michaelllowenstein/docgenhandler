"""Run checks in dependency order, in parallel where independent, with per-check timeouts."""
from __future__ import annotations

import fnmatch

import concurrent.futures as cf
import time
import traceback

from .checks import RUNNERS, Context, Result
from .config import AuditConfig, Check

PASSING = {"pass"}   # a dependency must fully pass; a warn (e.g. unconfirmed VIP) skips dependents


def select(cfg: AuditConfig, only: list[str] | None = None, skip: list[str] | None = None) -> list[Check]:
    """Filter by id (glob allowed, e.g. sql-*), tag or ref (ABC-123). Dependencies of selected checks are kept."""
    def hit(c: Check, keys: list[str]) -> bool:
        return any(fnmatch.fnmatchcase(c.id, k) or k in c.tags or k in c.refs for k in keys)
    chosen = [c for c in cfg.checks if (not only or hit(c, only)) and not (skip and hit(c, skip))]
    ids = {c.id for c in chosen}
    by_id = {c.id: c for c in cfg.checks}
    stack = list(chosen)
    while stack:
        for d in stack.pop().depends_on:
            if d not in ids:
                ids.add(d)
                stack.append(by_id[d])
    return [c for c in cfg.checks if c.id in ids]


def _one(c: Check, ctx: Context) -> Result:
    t0 = time.monotonic()
    try:
        r = RUNNERS[c.type](c, ctx)
    except Exception as e:  # a bug or an unexpected platform error must not stop the audit
        r = Result(c.id, "error", f"{type(e).__name__}: {e}",
                   {"trace": traceback.format_exc(limit=3)[-1500:]})
    r.duration_ms = int((time.monotonic() - t0) * 1000)
    return r


def run(cfg: AuditConfig, checks: list[Check], jobs: int | None = None,
        ctx: Context | None = None, progress=None) -> list[Result]:
    ctx = ctx or Context(ca_file=cfg.ca_file)
    pending = {c.id: c for c in checks}
    done: dict[str, Result] = {}
    with cf.ThreadPoolExecutor(max_workers=max(1, jobs or cfg.jobs)) as pool:
        running: dict[cf.Future, str] = {}
        while pending or running:
            for cid, c in list(pending.items()):
                if any(d in pending or d in running.values() for d in c.depends_on):
                    continue
                blocked = [d for d in c.depends_on if done[d].status not in PASSING]
                del pending[cid]
                if blocked:
                    done[cid] = Result(cid, "skip", f"skipped: {', '.join(blocked)} did not pass")
                    if progress:
                        progress(c, done[cid])
                    continue
                running[pool.submit(_one, c, ctx)] = cid
            if not running:
                continue
            finished, _ = cf.wait(running, return_when=cf.FIRST_COMPLETED)
            for f in finished:
                cid = running.pop(f)
                done[cid] = f.result()
                if progress:
                    progress(next(c for c in checks if c.id == cid), done[cid])
    return [done[c.id] for c in checks]
