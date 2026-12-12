#!/usr/bin/env python3
# @name: xml-peek
# @description: stream the first N records of a large print/extract XML and show their key fields
# @usage: xml-peek FILE [--record Print_Request] [--count 5] [--fields Header/Policy_Number,Header/Letter_Code]
# @when: a batch input file is too big to open in an editor and you need to know what is in it
# @tags: data, batch, triage
# @platform: any
"""Streams with iterparse so a multi-GB file costs only one record of memory. Read-only."""
import argparse
import sys

from lxml import etree


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="xml-peek")
    ap.add_argument("file")
    ap.add_argument("--record", default="Print_Request")
    ap.add_argument("--count", type=int, default=5)
    ap.add_argument("--fields", default="Header/Policy_Number,Header/Letter_Code,Header/Form_Number,Header/Company_Code")
    a = ap.parse_args(argv)
    fields = [f for f in a.fields.split(",") if f]
    seen = 0
    try:
        for _, el in etree.iterparse(a.file, events=("end",), tag=a.record, resolve_entities=False, no_network=True,
                                     huge_tree=True):
            seen += 1
            vals = "  ".join(f"{f.rsplit('/', 1)[-1]}={(el.findtext(f) or '').strip()!r}" for f in fields)
            print(f"#{seen:<4} line {el.sourceline:<7} {vals}")
            el.clear()
            if seen >= a.count:
                break
    except etree.XMLSyntaxError as e:
        print(f"parse error after {seen} record(s): {e}", file=sys.stderr)
        return 1
    if not seen:
        print(f"no <{a.record}> records found", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
