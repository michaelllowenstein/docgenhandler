"""Template validation matrix (the 02-template-validation-matrix.csv contract).

One row per template version x source/fixture x workflow x scenario. Status values:
PENDING, PASS, FAIL, BLOCKED, APPROVED_DIFFERENCE. Synthetic rehearsal rows must not be
added here; the matrix is the client evidence record.
"""
from __future__ import annotations

import csv
import datetime as dt
from collections import Counter, defaultdict
from pathlib import Path

COLS = ["case_id", "environment", "template_id", "template_version", "source_system", "fixture_id", "workflow",
        "scenario", "baseline_reference", "expected_result", "actual_result", "status", "job_or_request_id",
        "evidence_reference", "defect_id", "owner", "executed_at_with_timezone"]
STATUSES = ["PENDING", "PASS", "FAIL", "BLOCKED", "APPROVED_DIFFERENCE"]
WORKFLOWS = {"interactive", "batch", "designer", "other"}
ENVIRONMENTS = {"DEV", "TEST", "UAT", "PROD", "LOCAL"}
DONE = {"PASS", "APPROVED_DIFFERENCE"}


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as fh:
        rows = [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(fh)]
    return rows


def write(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    tmp.replace(path)


def check(rows: list[dict]) -> list[str]:
    problems, seen = [], set()
    for i, r in enumerate(rows, 2):
        cid = r.get("case_id", "")
        if not cid:
            problems.append(f"row {i}: case_id is empty")
        elif cid in seen:
            problems.append(f"row {i}: duplicate case_id {cid}")
        seen.add(cid)
        st = r.get("status", "")
        if st not in STATUSES:
            problems.append(f"{cid}: status {st!r} not in {STATUSES}")
        if r.get("environment") and r["environment"].upper() not in ENVIRONMENTS:
            problems.append(f"{cid}: environment {r['environment']!r} not in {sorted(ENVIRONMENTS)}")
        if r.get("workflow") and r["workflow"].lower() not in WORKFLOWS:
            problems.append(f"{cid}: workflow {r['workflow']!r} not in {sorted(WORKFLOWS)}")
        if st == "FAIL" and not r.get("defect_id"):
            problems.append(f"{cid}: FAIL needs a defect_id")
        if st in ("PASS", "FAIL", "APPROVED_DIFFERENCE") and not r.get("evidence_reference"):
            problems.append(f"{cid}: {st} needs an evidence_reference")
        if st in ("PASS", "FAIL", "APPROVED_DIFFERENCE") and not r.get("executed_at_with_timezone"):
            problems.append(f"{cid}: {st} needs executed_at_with_timezone")
        if st == "PASS" and not r.get("baseline_reference"):
            problems.append(f"{cid}: PASS without a baseline_reference (record BLOCKED or get one approved)")
        if r.get("source_system", "").lower() in ("rehearsal", "synthetic-rehearsal"):
            problems.append(f"{cid}: rehearsal rows do not belong in the client matrix")
    return problems


def next_id(rows: list[dict], prefix: str = "C") -> str:
    nums = [int(r["case_id"][len(prefix):]) for r in rows if r.get("case_id", "").startswith(prefix)
            and r["case_id"][len(prefix):].isdigit()]
    return f"{prefix}{(max(nums) + 1) if nums else 1:04d}"


def now_tz() -> str:
    return dt.datetime.now().astimezone().isoformat(timespec="minutes")


def add(path: Path, values: dict) -> dict:
    rows = read(path)
    row = {c: "" for c in COLS}
    row.update({k: v for k, v in values.items() if k in COLS and v is not None})
    row["case_id"] = row["case_id"] or next_id(rows)
    row["status"] = (row["status"] or "PENDING").upper()
    if any(r["case_id"] == row["case_id"] for r in rows):
        raise ValueError(f"case {row['case_id']} already exists")
    problems = check(rows + [row])
    mine = [p for p in problems if p.startswith(row["case_id"] + ":")]
    if mine:
        raise ValueError("; ".join(mine))
    rows.append(row)
    write(path, rows)
    return row


def update(path: Path, case_id: str, values: dict, stamp: bool = True) -> dict:
    rows = read(path)
    for r in rows:
        if r.get("case_id") == case_id:
            for k, v in values.items():
                if k in COLS and v is not None:
                    r[k] = v
            if "status" in values and values["status"]:
                r["status"] = values["status"].upper()
                if stamp and r["status"] != "PENDING" and not values.get("executed_at_with_timezone"):
                    r["executed_at_with_timezone"] = now_tz()
            mine = [p for p in check(rows) if p.startswith(case_id + ":")]
            if mine:
                raise ValueError("; ".join(mine))
            write(path, rows)
            return r
    raise KeyError(f"case {case_id} not found in {path}")


def coverage(rows: list[dict], target_templates: int = 0) -> dict:
    by_status = Counter(r.get("status", "") for r in rows)
    per_t: dict[str, list[str]] = defaultdict(list)
    for r in rows:
        per_t[r.get("template_id", "")].append(r.get("status", ""))
    t_state = {}
    for t, sts in per_t.items():
        s = set(sts)
        if "FAIL" in s:
            t_state[t] = "FAIL"
        elif "BLOCKED" in s:
            t_state[t] = "BLOCKED"
        elif s <= DONE:
            t_state[t] = "PASS"
        else:
            t_state[t] = "PENDING"
    tcount = Counter(t_state.values())
    denom = target_templates or len(per_t)
    return {"cases": len(rows), "by_status": {s: by_status.get(s, 0) for s in STATUSES},
            "templates_touched": len(per_t), "templates_target": denom,
            "templates_by_state": {s: tcount.get(s, 0) for s in ("PASS", "FAIL", "BLOCKED", "PENDING")},
            "templates_passed_pct": round(100 * tcount.get("PASS", 0) / denom, 1) if denom else 0.0,
            "by_workflow": dict(Counter(r.get("workflow", "") for r in rows)),
            "by_source": dict(Counter(r.get("source_system", "") for r in rows))}
