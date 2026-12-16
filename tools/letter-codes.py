#!/usr/bin/env python3
# @name: letter-codes
# @description: count Letter_Code / Form_Number / Company_Code combinations across a folder of XML
# @usage: letter-codes DIR [--out counts.csv]
# @when: deciding which templates a day's intake actually exercises, or checking a corpus covers a family
# @tags: data, inventory, coverage
# @platform: any
import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

from lxml import etree


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="letter-codes")
    ap.add_argument("dir")
    ap.add_argument("--record", default="Print_Request")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    counts: Counter = Counter()
    bad = 0
    for f in sorted(Path(a.dir).rglob("*.xml")):
        try:
            for _, el in etree.iterparse(str(f), events=("end",), tag=a.record, resolve_entities=False,
                                         no_network=True, huge_tree=True):
                counts[tuple((el.findtext(p) or "").strip() for p in
                             ("Header/Letter_Code", "Header/Form_Number", "Header/Company_Code"))] += 1
                el.clear()
        except etree.XMLSyntaxError:
            bad += 1
    rows = [("letter_code", "form_number", "company_code", "records")] + [k + (n,) for k, n in counts.most_common()]
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as fh:
            csv.writer(fh).writerows(rows)
        print(f"{len(rows) - 1} combination(s) -> {a.out}")
    else:
        for r in rows:
            print(f"{r[0]:<36} {r[1]:<14} {r[2]:<8} {r[3]}")
    if bad:
        print(f"{bad} file(s) did not parse; run dgh pf validate on them", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
