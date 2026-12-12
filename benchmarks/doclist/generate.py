#!/usr/bin/env python3
"""Generate a synthetic CCM document list with golden answers.

The shape mirrors a real repository export seen during onboarding (column set,
NULL tokens, spreadsheet-truncated timestamps, a placeholder row, two dominant
categories, many dated backups per family, change-ticket suffixes, jurisdiction
copies, personal test documents) but every name is invented. No client data
lives in the toolkit repository.

Usage: generate.py OUT.csv GOLDEN.csv [--families 110] [--seed 7]
"""
from __future__ import annotations

import argparse
import csv
import random

PRODUCT_STEMS = ["TRM", "WLX", "ULB", "ANX", "CRT", "GWX", "DTX", "EZX", "IOT", "MLC"]
LETTER_STEMS = ["DECLINE_POSTPONE", "DELIVERY_REQS", "BILL_NOTICE", "CLAIM_EOB_DEATH", "RATE_CHANGE",
                "WITHDRAW_REQUEST", "PREMIUM_CHG", "REINSTATE_OFFER", "LOAN_REQUEST_BATCH", "FORM_REQUEST",
                "WELCOME_LTR", "EFT_RETURNED", "PHYSICIAN_INFO", "CONV_DECREASE", "COLL_ASSIGN"]
# Names that look like keywords but are production documents: the traps.
TRAPS = ["ATTESTATION_LETTER", "LATEST_RATES_NOTICE", "WITHDRAWAL_CONFIRMATION", "CONTEST_PERIOD_NOTICE",
         "SAVINGS_RIDER", "NEWBORN_RIDER_NOTICE", "PRIORITY_MAIL_COVER", "OLDER_AGE_DISCLOSURE"]
TICKET_KEYS = ["CHG", "PRJ", "OPS", "RFC"]
PEOPLE = ["Alex", "Sam", "Kim", "Lee"]
CHANGES = ["signature changes", "address block alignment", "state disclosure update", "rate refresh",
           "barcode change", "rider wording", "home office address change"]


def date(rng: random.Random) -> str:
    m, d, y = rng.randint(1, 12), rng.randint(1, 28), rng.randint(2019, 2025)
    style = rng.choice(["{m}-{d}-{y}", "{m}/{d}/{y}", "{m}-{d}-{yy}", "{mm}{dd}{y}"])
    return style.format(m=m, d=d, y=y, yy=str(y)[2:], mm=f"{m:02d}", dd=f"{d:02d}")


def backup_name(base: str, rng: random.Random) -> str:
    ticket = f"{rng.choice(TICKET_KEYS)}-{rng.randint(100, 9999)}"
    return rng.choice([
        f"{base} - Backup {date(rng)}",
        f"{base} - Before {ticket}",
        f"{base} - Before {rng.choice(CHANGES)}",
        f"{base} - Backup before {rng.choice(CHANGES)}",
        f"{base}_Backup",
        f"{base}-backup-{date(rng)}",
        f"{base}-PreNY",
        f"{base} - Before NY",
        f"{base}_backupPre{rng.choice(['MLTA', 'FAST', 'TUNE'])}",
        f"{base}-Before{rng.choice(['Inforce', 'BillMe1', 'Reprice'])}Letter",
        f"{base}_OLD",
        f"{base}Copy{rng.randint(1, 3)}A",
        f"{base} - SAVE",
    ])


def variant_name(base: str, rng: random.Random) -> str:
    return rng.choice([
        f"{base} - NEW for LOB",
        f"{base}_NEW",
        f"{base} - With NY Version",
        f"{base} - INCLUDES {rng.choice(TICKET_KEYS)}-{rng.randint(100, 999)}",
        f"{base}-Without-Scanline-Suppression",
        f"{base} - After {rng.choice(CHANGES)}",
    ])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("golden")
    ap.add_argument("--families", type=int, default=110)
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    rng = random.Random(a.seed)
    rows, golden = [], []
    next_id = iter(range(100, 10_000_000, rng.randint(3, 7)))

    def add(name: str, cat: str, role: str, family: str) -> None:
        did = str(next(next_id))
        rows.append({"DOCUMENT_ID": did, "NAME": name, "CATEGORY_NAME": cat,
                     "NEEDS_COMPILE": rng.choice("01"), "NEEDS_MIGRATION": "1" if rng.random() < 0.93 else "0",
                     "LAST_MODIFIED_TIME": f"{rng.randint(0, 59):02d}:{rng.randint(0, 59):02d}.{rng.randint(0, 9)}",
                     "DOC_KIND": "Document", "CHECKED_OUT_BY": "NULL"})
        golden.append({"DOCUMENT_ID": did, "NAME": name, "role": role, "family": family})

    rows.append({"DOCUMENT_ID": "0", "NAME": "NULL", "CATEGORY_NAME": "NULL", "NEEDS_COMPILE": "1",
                 "NEEDS_MIGRATION": "1", "LAST_MODIFIED_TIME": "21:47.0", "DOC_KIND": "Document",
                 "CHECKED_OUT_BY": "NULL"})
    golden.append({"DOCUMENT_ID": "0", "NAME": "", "role": "invalid", "family": ""})
    used = set()
    for i in range(a.families):
        if i < len(TRAPS):
            base, cat = TRAPS[i], "Correspondences_Cat"
        elif rng.random() < 0.55:
            base, cat = f"{rng.choice(PRODUCT_STEMS)}{rng.randint(1000, 9999)}{rng.choice(['', '', 'NY', 'WL'])}", "Policies_Cat"
        else:
            base, cat = f"{rng.choice(LETTER_STEMS)}_{rng.randint(10000, 29999)}", "Correspondences_Cat"
        if base.casefold() in used:
            continue
        used.add(base.casefold())
        if rng.random() < 0.35 or i < len(TRAPS):   # the real list often omits the production doc
            add(base, cat, "production", base)
        for _ in range(rng.choice([0, 1, 1, 2, 2, 3, 4, 6, 9])):
            add(backup_name(base, rng), cat, "backup", base)
        if rng.random() < 0.12:
            add(variant_name(base, rng), cat, "variant", base)
        if rng.random() < 0.05:
            add(f"{base} - Demo", cat, "test", base)
        # Known hard cases seen in real lists, kept so the score stays honest:
        # a personal working copy with no keyword, and a run-together variant name.
        if rng.random() < 0.04:
            add(f"{base}_{rng.choice(PEOPLE).upper()}", cat, "test", base)
        if rng.random() < 0.03:
            add(f"{base}CertOnly", cat, "variant", base)
    for person in PEOPLE:
        name = f"{person}test_{rng.choice(['Pol', 'Corr', 'Riders'])}"
        add(name, "Policies_Cat", "test", name)
    add("Temp", "Policies_Cat", "test", "Temp")
    rng.shuffle(rows)
    for path, data in ((a.out, rows), (a.golden, golden)):
        with open(path, "w", encoding="utf-8", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(data[0].keys()), lineterminator="\n")
            w.writeheader()
            w.writerows(data)


if __name__ == "__main__":
    main()
