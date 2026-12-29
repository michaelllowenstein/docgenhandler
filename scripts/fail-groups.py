#!/usr/bin/env python3
# @name: fail-groups
# @description: sort failed batch records by cause, write a DEV test card for one group, and compare the logs before and after a fix
# @usage: fail-groups list LOGS | card GROUP LOGS --out DIR | verify GROUP --before LOGS --after LOGS
# @when: a batch fails on several documents and you want to work on one cause at a time without touching the server
# @tags: batch, triage, migration, retest
# @platform: any
"""Work through failed batch documents one cause at a time.

Only reads logs. It never starts a job, never contacts xPression and never prints a record ID or a field value.
`card` writes one Markdown file to the folder you name, and refuses an xPression server folder.

Exit codes: list 0 none, 1 failures found. verify 0 passed, 1 still failing, 3 not exercised. 2 is a usage error.
"""
from __future__ import annotations

import argparse
import glob
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

ID = re.compile(r"\[(?:GUID|UNIQUE_ID)=([^\]]+)\]")
NAME = re.compile(r"(?<![A-Za-z0-9_.\[=])[A-Z][A-Za-z]+(?:_[A-Za-z0-9]+)+(?![A-Za-z0-9_])|\b[A-Z]{2,4}\d{4}[A-Z]{0,2}(?=\.xml\b)")
SKIP = re.compile(r"^(BDT_|BATRUN|AAALOGO|Client_|Plain_|Agent_Copy|TEMP_|Tray_|Standard|Sub_|York_|Vendor_|UNIQUE_|MRII_|Main_|Closing_|AMOUNT_|.*\d{6,})")
BDT = re.compile(r"BDTName is\s*:\s*([\w-]+)")                     # the document xPression chose for this record
PIECE = re.compile(r"Cleaning CustomerData inside ([\w. -]+?) (?:Start|Complete)")
THREAD = re.compile(r"\[((?:\w*Worker_\d+)|(?:pool-\d+-thread-\d+)|main)\]")
EXIT = re.compile(r"(?:error|exit) level(?: of)?\D{0,3}(\d+)", re.I)

# Order matters: a failed record goes to the first group whose signal it has.
# (key, pattern, proven, what it is, offline check, DEV simulation, fix options, owner)
GROUPS = [
    ("jdom", r"JDOMException", True, "23.4 took its old-package path and needed a Java class it no longer ships",
     "None on the XML. List the xPresso (Word and InDesign) documents this document uses and check which have no 23.4 revision",
     "Run the same single record twice in a row. If only the first run fails, something is built or cached on first use",
     "(1) check the xPresso document out and in with the 23.4 client, then rerun, (2) OpenText's library fix", "Template owner, Larry"),
    ("java-class", r"NoClassDefFoundError|ClassNotFoundException", True, "another missing Java class",
     "None. Compare the library folders on DEV and TEST", "Run one record", "Library fix from OpenText", "Larry, OpenText"),
    ("attachment", r"FAST_Attachments.*(?:not found|cannot find|No such file|FileNotFound|does not exist)|(?:not found|cannot find|No such file|FileNotFound|does not exist).*FAST_Attachments", True,
     "an attachment file wasn't in the Ready folder",
     "Check that every attachment named in the XML is in FAST_Attachments\\Ready before the run",
     "Run one record with its attachment in place, then without it", "(1) put the files back before a rerun, (2) check for files before the job starts", "FAST job owner"),
    ("empty-piece", r'"html" is null', True, "a Word text piece with no content",
     "None. Open the piece named in the log in xDesign or xPresso", "Preview one record that uses the piece",
     "Save the piece again with content, or remove it", "Template owner"),
    ("no-category", r"category for the BDT", True, "the document has no category in this environment",
     "Compare the document's category in DEV and TEST", "Run one record", "Set the category to match the working environment", "Template owner"),
    ("too-long", r"right truncation|would be truncated", True, "a value longer than its field allows",
     "xml-triage scan FILE --log LOG names the field, the length and the limit",
     "Run one record as it is, then a copy with the value shortened", "Widen the field in the data source definition", "Data source owner"),
    ("null-value", r"NullValue\s*:\s*getStringValue", True, "a value the template needs is empty",
     "Compare the failing record with a passing one for the same letter and look for a field that is empty or absent",
     "Run the failing record, then a copy with the field filled in", "(1) send the value, (2) let the template handle an empty one", "Data or template owner"),
    ("no-recipient", r"No recipients defined", False, "the record produced no recipient, so the document came out empty",
     "Compare recipient fields in a failing and a passing record. Check that passing records don't log the same message",
     "Run the failing record, then a copy with the recipient fields from a synthetic record", "(1) send the recipient data, (2) correct the recipient rule", "Data or template owner"),
    ("amount-format", r"formatting variable", False, "a value doesn't fit the variable's number format",
     "xml-triage scan FILE --log LOG shows the value's shape, such as 9,999.99",
     "Run one record as it is, then a copy with a plain number (xml-triage repair --plan)",
     "(1) send a plain number, (2) remove the number format from the variable", "Data or template owner"),
]
KEYS = [g[0] for g in GROUPS]
RX = [(g[0], re.compile(g[1], re.I)) for g in GROUPS]
INFO = {g[0]: g for g in GROUPS}


def fail(msg: str) -> None:
    print(f"error: {msg}", file=sys.stderr)
    raise SystemExit(2)


def expand(items: list[str]) -> list[Path]:
    out: list[Path] = []
    for item in items:
        p = Path(item)
        hits = sorted(p.glob("*.log")) if p.is_dir() else [p] if p.is_file() else [Path(x) for x in sorted(glob.glob(item))]
        if not hits:
            fail(f"nothing matches {item}")
        out += hits
    return list(dict.fromkeys(out))


def read(p: Path) -> dict:
    """One log: failed records with their cause and letter, and every record seen."""
    signals: dict = defaultdict(set)
    letter: dict = {}
    sure: set = set()
    piece: dict = {}
    current: dict = {}
    failed: set = set()
    last, thread, level, stopped = None, "", "-", False
    with open(p, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if t := THREAD.search(line):         # workers write to one log, so follow the record per thread
                thread = t[1]
                last = current.get(thread)
            if m := ID.search(line):
                last = current[thread] = m[1]
                signals[last]
            if m := BDT.search(line):
                letter[last or "(none)"] = m[1]
                sure.add(last or "(none)")
            if m := PIECE.search(line):
                piece[last or "(none)"] = m[1]
            if m := EXIT.search(line):
                level = m[1]
            for key, rx in RX:
                if rx.search(line):
                    signals[last or "(none)"].add(key)
            for m in NAME.finditer(line):
                if (last or "(none)") not in sure and not SKIP.match(m[0]) and m[0].upper() == m[0]:
                    letter[last or "(none)"] = m[0]
            stopped = stopped or "BATRUN3150" in line or "BATRUN3151" in line or level in ("3", "4")
            if "BATRUN3152" in line:
                failed.add(last or "(none)")
    # A job that stops outright logs no BATRUN3152, so an exception in one of those counts as a failure
    if stopped and not failed:
        failed = {r for r, k in signals.items() if any(INFO[x][2] for x in k)}
    cause = {r: next((k for k in KEYS if k in signals[r]), "other") for r in failed}
    return {"file": p, "signals": dict(signals), "letter": letter, "piece": piece, "failed": cause}


def cmd_list(a) -> int:
    logs = [read(p) for p in expand(a.logs)]
    total: Counter = Counter()
    letters: dict = defaultdict(Counter)
    runs: dict = defaultdict(set)
    pieces: dict = defaultdict(Counter)
    passed: Counter = Counter()
    for i, g in enumerate(logs):
        for r, k in g["failed"].items():
            total[k] += 1
            runs[k].add(i)
            letters[k][g["letter"].get(r, "not named")] += 1
            if r in g["piece"]:
                pieces[k][g["piece"][r]] += 1
        for r, s in g["signals"].items():
            if r not in g["failed"]:
                passed.update(s - {"java-class"} if "jdom" in s else s)
    print(f"{len(logs)} log(s), {sum(total.values())} failed record(s)")
    for k in [*KEYS, "other"]:
        if total[k] or passed[k]:
            what = INFO[k][3] if k in INFO else "no pattern this tool knows; read the lines before BATRUN3152"
            print(f"\n{k}: {total[k]} failed in {len(runs[k])} run(s). {what[0].upper() + what[1:]}")
            if letters[k]:
                print("  letters: " + ", ".join(f"{n} x{c}" for n, c in letters[k].most_common(8)))
            if pieces[k]:
                print("  last piece before it: " + ", ".join(f"{n} x{c}" for n, c in pieces[k].most_common(5)))
            if passed[k]:
                print(f"  same message on {passed[k]} record(s) that did NOT fail, so it isn't enough on its own")
            elif k in INFO and not INFO[k][2]:
                print("  only seen on failed records here, which makes it a stronger lead")
    return 1 if total else 0


def cmd_card(a) -> int:
    logs = [read(p) for p in expand(a.logs)]
    d = str(a.out).replace("/", "\\").lower()
    if re.search(r"(tst|dev|prd)xpression|\\shared\\xpression|customerdata|fast_attachments|pfish", d):
        fail("--out points at a server or watched folder; use a local folder such as C:\\work\\evidence")
    hit = [(g, r) for g in logs for r, k in g["failed"].items() if k == a.group]
    if not hit:
        fail(f"no failed record in group {a.group}; run `list` first")
    names = Counter(g["letter"].get(r, "not named") for g, r in hit)
    bad = set(names)
    ok = Counter(n for g in logs for r, n in g["letter"].items() if r not in g["failed"])
    _, _, proven, what, offline, sim, fix, owner = INFO[a.group]
    same = [n for n in names if ok[n]]
    control = same[0] if same else next((n for n, _ in ok.most_common() if n not in bad), "choose one that passed")
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    f = out / f"card-{a.group}.md"
    if f.exists():
        fail(f"{f} already exists; use a new folder")
    f.write_text(f"""# Test card: {a.group}

**Cause:** {what}. {'The log shows it directly.' if proven else 'This is a lead: the log shows a warning, not the exception itself.'}
**Failed records:** {len(hit)} in {len({id(g) for g, _ in hit})} run(s)
**Letters:** {', '.join(f'{n} x{c}' for n, c in names.most_common())}
**Last piece before the failure:** {', '.join(f'{n} x{c}' for n, c in Counter(g['piece'].get(r, 'not logged') for g, r in hit).most_common(5))}
**Likely owner:** {owner}

| Step | What to do | Result |
|---|---|---|
| 1. Offline | {offline} | |
| 2. Prepare | Copy ONE failing input record to a local folder (`xml-triage extract`). Never work in the watched folder | |
| 3. Reproduce in DEV | {sim}. Ask the job owner to start it, with output to a test folder and no post-batch step | |
| 4. Control | Run {control} the same way. It should pass before and after | |
| 5. Try one fix in DEV | {fix} | |
| 6. Compare | `dgh tools run fail-groups verify {a.group} --before OLD.log --after NEW.log` | |

**Passes when:** the same letters run again, none fails in this group, no new group appears, and someone has looked at the printed page.
**Stop if:** DEV doesn't fail the same way. Compare the document versions first, because a fix can't be shown there.
""", encoding="utf-8")
    print(f"wrote {f}")
    return 0


def cmd_verify(a) -> int:
    before, after = [read(p) for p in expand(a.before)], [read(p) for p in expand(a.after)]
    was = {g["letter"].get(r, "not named") for g in before for r, k in g["failed"].items() if k == a.group}
    if not was:
        fail(f"no failed record in group {a.group} in the --before logs")
    now = Counter(g["letter"].get(r, "not named") for g in after for r, k in g["failed"].items() if k == a.group)
    ran = {n for g in after for n in g["letter"].values()}
    others = Counter(k for g in after for k in g["failed"].values() if k != a.group)
    missing = sorted(n for n in was if n not in ran)
    print(f"failed before: {', '.join(sorted(was))}")
    if now:
        print(f"STILL FAILING: {', '.join(f'{n} x{c}' for n, c in now.items())}")
        return 1
    if others:
        print("OTHER FAILURES now: " + ", ".join(f"{k} x{c}" for k, c in others.items()))
        return 1
    if missing:
        print(f"NOT EXERCISED: {', '.join(missing)} did not run in the --after logs, so a clean result proves nothing")
        return 3
    print("PASSED in the logs. Check the printed page before closing.")
    return 0


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="fail-groups", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("list", help="count failed records by cause")
    s.add_argument("logs", nargs="+")
    s.set_defaults(fn=cmd_list)
    s = sub.add_parser("card", help="write the test card for one group")
    s.add_argument("group", choices=KEYS)
    s.add_argument("logs", nargs="+")
    s.add_argument("--out", required=True)
    s.set_defaults(fn=cmd_card)
    s = sub.add_parser("verify", help="compare logs from before and after a fix")
    s.add_argument("group", choices=KEYS)
    s.add_argument("--before", nargs="+", required=True)
    s.add_argument("--after", nargs="+", required=True)
    s.set_defaults(fn=cmd_verify)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except OSError as e:
        fail(str(e))
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
