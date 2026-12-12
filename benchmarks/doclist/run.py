#!/usr/bin/env python3
"""Score `dgh inventory` against a golden file and time it.

Usage: run.py DOCLIST.csv GOLDEN.csv [--scale N]
Prints per-role precision/recall, family accuracy and rows/second. With --scale
it also times a list N times larger (rows duplicated with new ids) to show the
importer stays linear for repository-sized exports.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from docgenhandler import inventory  # pyright: ignore[reportAttributeAccessIssue] # noqa: E402


def score(docs: list[dict], golden: list[dict]) -> dict:
    gold = {g["DOCUMENT_ID"]: g for g in golden}
    tp, fp, fn = Counter(), Counter(), Counter()
    fam_ok = fam_n = 0
    misses = []
    for d in docs:
        g = gold[d["document_id"]]
        if d["role"] == g["role"]:
            tp[g["role"]] += 1
        else:
            fp[d["role"]] += 1
            fn[g["role"]] += 1
            misses.append(f"{g['NAME']!r}: expected {g['role']}, got {d['role']} ({d['reason']})")
        if g["role"] != "invalid":
            fam_n += 1
            fam_ok += d["family"].casefold() == g["family"].casefold()
            if d["family"].casefold() != g["family"].casefold():
                misses.append(f"{g['NAME']!r}: family expected {g['family']!r}, got {d['family']!r}")
    roles = {}
    for r in inventory.ROLES:
        p = tp[r] / (tp[r] + fp[r]) if tp[r] + fp[r] else 1.0
        rc = tp[r] / (tp[r] + fn[r]) if tp[r] + fn[r] else 1.0
        roles[r] = {"precision": round(p, 3), "recall": round(rc, 3), "support": tp[r] + fn[r]}
    return {"rows": len(docs), "role_accuracy": round(sum(tp.values()) / len(docs), 4),
            "family_accuracy": round(fam_ok / fam_n, 4), "roles": roles, "misses": misses[:20]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("doclist")
    ap.add_argument("golden")
    ap.add_argument("--scale", type=int, default=0)
    a = ap.parse_args()
    rows = inventory.read_rows(Path(a.doclist))
    with open(a.golden, encoding="utf-8", newline="") as fh:
        golden = list(csv.DictReader(fh))
    profile = inventory.Profile()
    t0 = time.perf_counter()
    result = inventory.analyze(rows, profile)
    elapsed = time.perf_counter() - t0
    report = score(result["documents"], golden)
    report["seconds"] = round(elapsed, 4)
    if a.scale:
        big = [dict(r, DOCUMENT_ID=f"{r['DOCUMENT_ID']}{k:05d}", NAME=f"{r['NAME']}") for k in range(a.scale) for r in rows]
        t0 = time.perf_counter()
        inventory.analyze(big, profile)
        report["scale"] = {"rows": len(big), "seconds": round(time.perf_counter() - t0, 3)}
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
