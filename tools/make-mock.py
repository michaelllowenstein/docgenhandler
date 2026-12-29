#!/usr/bin/env python3
# @name: make-mock
# @description: build a synthetic mock data set (XML, PDF, PostScript, logs, job history, PFISH folders, Jira) for every dgh command
# @usage: make-mock NEW_FOLDER
# @when: you need realistic inputs without touching client data, e.g. to rehearse a runbook or check a dgh release
# @tags: data, mock, testing
# @platform: any
"""Build a complete, synthetic mock data set for exercising every dgh command.

    python tools/make-mock.py ~/work/mock            (WSL / CloudPC)
    .venv\\Scripts\\python.exe tools\\make-mock.py C:\\work\\mock   (jumpbox / CloudPC PowerShell)

Standard library only. Nothing here is client data: every name, number and address is generated
from a fixed seed, so two runs produce the same files. The folder it writes:

  xml/            12 Print_Request records (one per file) built on the masked T001 sample's structure, so
                  they pass the engagement XSD; every identity, address, date and amount is regenerated
  xml-batch/      one Print_Requests file holding all 12 (for pf split / profile)
  records/        one flat record as .json and .csv (for dgh normalize)
  xml-broken/     a malformed record, an over-length address (CORE-764) and a 63-digit scanline (CORE-710)
  corpus/baseline/T001..T003/   4.6 stand-in outputs: XML, PDF, PostScript, TXT
  corpus/candidate/T001..T003/  23.4 stand-in outputs: same names; T002 has a changed Face_Amount and text,
                                T003 has a moved address block and a PostScript page change
  logs/liberty/   messages.log, http_access.log (6017, CWNEN1000E, 401, corrBatchJob)
  logs/jobs/      job logs for J100 (fast) and J200 (slow) with per-document start/end lines
  logs/postbatch/ Post_Batch output with robocopy error 16, Policy.XML missing, JDOM missing
  jobhistory/     prod46_jobhistory.csv in the TIMINGS.md section 5 shape
  pfish/{input,archive,output}/   files in every reconcile state
  jira/           an issue export with a Status column
  deploys.csv     one deploy window for timings --deploys
"""
from __future__ import annotations

import csv
import json
import datetime as dt
import os
import random
import re
import sys
import zlib
import xml.etree.ElementTree as ET
from pathlib import Path

SEED = 20261216
FIRST = ["Avery", "Jordan", "Morgan", "Riley", "Casey", "Taylor", "Quinn", "Parker", "Rowan", "Sawyer", "Emerson", "Hayden"]
LAST = ["Brown", "Garcia", "Nguyen", "Patel", "Smith", "Okafor", "Lindqvist", "Moreau", "Kowalski", "Haddad", "Ibarra", "Sato"]
STREETS = ["Cedar Ln", "Maple Ave", "Oak St", "Pine Ct", "Elm Dr", "Birch Rd"]
CITIES = [("Sacramento", "CA", "California"), ("Austin", "TX", "Texas"), ("Columbus", "OH", "Ohio"),
          ("Livonia", "MI", "Michigan"), ("Tampa", "FL", "Florida"), ("Denver", "CO", "Colorado")]
FORMS = [("TRM1201", "Frantest_Pol"), ("ULA3701", "ULA_Pol"), ("TRM2001", "TRM_Pol")]


SAMPLE = Path(__file__).resolve().parent.parent / "engagements" / "aaalife" / "samples" / "T001_policy.masked.xml"


def record(i: int, rnd: random.Random, long_field: bool = False, long_scanline: bool = False) -> str:
    """One Print_Request shaped exactly like the masked T001 sample (so it passes the engagement XSD),
    with every identity, address, date and amount field regenerated from the seed."""
    tree = ET.parse(SAMPLE)
    first, last = rnd.choice(FIRST), rnd.choice(LAST)
    city, st, stname = rnd.choice(CITIES)
    zipc = f"{rnd.randrange(10000, 99999)}"
    pol = f"9{rnd.randrange(10**8, 10**9)}"                      # 10 digits starting with 9: not an AAA Life number
    form, letter = FORMS[i % len(FORMS)]
    names = {}
    guid = ""
    addr = f"{rnd.randrange(100, 9999)} {rnd.choice(STREETS)}"
    if long_field:
        addr += " Building " + "X" * 120                          # over any sane column length (CORE-764 shape)
    scan = "".join(str(rnd.randrange(10)) for _ in range(63 if long_scanline else 50))   # bank limit is 50 (CORE-710)
    eff = dt.date(2014, 1, 1) + dt.timedelta(days=rnd.randrange(0, 4000))
    dob = dt.date(1950, 1, 1) + dt.timedelta(days=rnd.randrange(0, 18000))
    for e in tree.iter():
        if len(e) or e.text is None or not e.text.strip():
            continue
        tag = e.tag
        if tag == "Policy_Number":
            e.text = pol
        elif tag == "GUID":                                        # one GUID per record, as in the export
            e.text = guid = guid or f"H{rnd.randrange(16**9, 16**10):010X}"
        elif tag == "Requestor_Id":
            e.text = f"H{rnd.randrange(16**9, 16**10):010X}"
        elif tag == "Extra_String" and len(e.text) > 2 and e.text[-2:].isalpha():
            e.text = e.text[:-2] + st                               # state form code follows the jurisdiction
        elif tag in ("Full_Name", "Insured_Name"):
            e.text = names.setdefault(e.text, f"{rnd.choice(FIRST)} {rnd.choice(LAST)}" if names else f"{first} {last}")
        elif tag == "Requester_Name":
            e.text = f"{rnd.choice(LAST)}, {rnd.choice(FIRST)}"
        elif tag == "Address_Line_1":
            e.text = addr
        elif tag == "Address_Line_2":
            e.text = f"Apt {rnd.randrange(1, 40)}"
        elif tag == "City":
            e.text = city
        elif tag in ("State", "Jurisdiction", "Issue_State"):
            e.text = st
        elif tag in ("State_Desc", "Jurisdiction_Desc", "Issue_State_Desc"):
            e.text = stname
        elif tag == "Zip":
            e.text = zipc
        elif tag == "CSZ":
            e.text = f"{city}, {st} {zipc}"
        elif tag == "DOB":
            e.text = dob.isoformat()
        elif tag == "Effective_Date":
            e.text = eff.isoformat()
        elif tag in ("Main_Phone", "Work_Phone", "Phone_3", "Main_Fax"):
            e.text = f"555-01{rnd.randrange(10, 99)}"
        elif tag in ("Member_Number", "Client_Number"):
            e.text = f"{rnd.randrange(10**7, 10**8)}"
        elif tag == "Scanline":
            e.text = scan
        elif tag == "Face_Amount":
            e.text = str(rnd.choice([50000, 100000, 250000, 500000]))
        elif tag in ("Form_Number", "DLS_Product"):
            e.text = form
        elif tag == "Letter_Code":
            e.text = letter
    return "<?xml version='1.0' encoding='UTF-8'?>\n" + ET.tostring(tree.getroot(), encoding="unicode") + "\n"


# ---------------------------------------------------------------- tiny PDF and PostScript writers
def pdf(path: Path, lines: list[tuple[float, float, str]], pages: int = 1) -> None:
    """Valid PDF with Helvetica text at (x, y-from-top) points on a US Letter page."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for p in range(pages):
        ops = "".join(f"BT /F1 10 Tf {x:.1f} {792 - y:.1f} Td ({t.replace('(', '[').replace(')', ']')}) Tj ET\n"
                      for x, y, t in lines) + f"BT /F1 8 Tf 520 30 Td (Page {p + 1} of {pages}) Tj ET\n"
        data = zlib.compress(ops.encode("latin-1"))
        objs.append(f"<< /Length {len(data)} /Filter /FlateDecode >>stream\n".encode() + data + b"\nendstream")
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {len(objs)} 0 R >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {pages} >>"
    out, offs = bytearray(b"%PDF-1.4\n"), []
    for n, o in enumerate(objs, 1):
        offs.append(len(out))
        body = o if isinstance(o, bytes) else o.encode("latin-1")
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offs).encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    path.write_bytes(bytes(out))


def ps(path: Path, lines: list[tuple[float, float, str]], pages: int = 1) -> None:
    body = ["%!PS-Adobe-3.0", "%%Creator: dgh make-mock", f"%%Pages: {pages}", "%%DocumentNeededResources: font Helvetica",
            "%%EndComments", "<< /PageSize [612 792] /Duplex false >> setpagedevice"]
    for p in range(pages):
        body += [f"%%Page: {p + 1} {p + 1}", "/Helvetica findfont 10 scalefont setfont"]
        body += [f"{x:.1f} {792 - y:.1f} moveto ({t.replace('(', '[').replace(')', ']')}) show" for x, y, t in lines]
        body += ["showpage"]
    body += ["%%EOF", ""]
    path.write_text("\n".join(body), encoding="latin-1")


def letter(name: str, addr: str, city: str, shift: float = 0.0, extra: str = "") -> list[tuple[float, float, str]]:
    return [(72, 60, "AAA Life Insurance Company"), (72, 150 + shift, name), (72, 162 + shift, addr),
            (72, 174 + shift, city), (72, 260, "Dear Policyholder,"),
            (72, 280, "Your policy documents are enclosed." + extra), (72, 300, "Sincerely, Customer Service")]


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    root = Path(argv[0]).expanduser()
    if root.exists() and any(root.iterdir()):
        print(f"{root} exists and is not empty; give a new folder")
        return 2
    rnd = random.Random(SEED)
    d = lambda *p: (root.joinpath(*p).mkdir(parents=True, exist_ok=True), root.joinpath(*p))[1]

    # XML records
    recs = [record(i, rnd) for i in range(12)]
    for i, r in enumerate(recs, 1):
        (d("xml") / f"PR_{i:03d}.xml").write_text(r, encoding="utf-8")
    inner = "".join(r.split("<Print_Requests>")[1].split("</Print_Requests>")[0] for r in recs)
    (d("xml-batch") / "Policy_Print_batch.xml").write_text(
        f"<?xml version='1.0' encoding='UTF-8'?>\n<Print_Requests>{inner}</Print_Requests>\n", encoding="utf-8")
    (d("xml-broken") / "PR_bad_unclosed.xml").write_text(recs[0].replace("</Header>", "", 1), encoding="utf-8")
    (d("xml-broken") / "PR_long_field.xml").write_text(record(99, rnd, long_field=True), encoding="utf-8")
    (d("xml-broken") / "PR_long_scanline.xml").write_text(record(98, rnd, long_scanline=True), encoding="utf-8")

    # flat records for `dgh normalize` (one object / one row each)
    flat = {"Policy_Number": "9100000001", "Letter_Code": "Frantest_Pol", "Form_Number": "TRM1201",
            "Full_Name": "Avery Brown", "Premium": "123.40", "Effective_Date": "2014-01-23"}
    (d("records") / "PR_001.json").write_text(json.dumps(flat, indent=2), encoding="utf-8")
    with (d("records") / "PR_001.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(flat)); w.writeheader(); w.writerow(flat)

    # corpus: T001 identical, T002 text change, T003 moved address block + page change
    for side in ("baseline", "candidate"):
        for t in ("T001", "T002", "T003"):
            f = d("corpus", side, t)
            name, addr, city = "Avery Brown", "8268 Cedar Ln", "Sacramento CA 95814"
            shift = 30.0 if (side == "candidate" and t == "T003") else 0.0
            extra = " Thank you." if (side == "candidate" and t == "T002") else ""
            pages = 2 if (side == "candidate" and t == "T003") else 1
            pdf(f / f"{t}_letter.pdf", letter(name, addr, city, shift, extra))
            ps(f / f"{t}_letter.ps", letter(name, addr, city, shift, extra), pages=pages)
            (f / f"{t}_letter.txt").write_text(f"{name}\n{addr}\n{city}\nYour policy documents are enclosed.{extra}\n"
                                               "Printed on 2026-12-15 10:00\n")
            xml = recs[int(t[-1])]
            if side == "candidate" and t == "T002":
                xml = re.sub(r"<Face_Amount>\d+</Face_Amount>", "<Face_Amount>999999</Face_Amount>", xml, count=1)
            (f / f"{t}_request.xml").write_text(xml, encoding="utf-8")

    # logs
    lib = d("logs", "liberty")
    (lib / "messages.log").write_text("\n".join([
        "[12/15/26, 9:58:01:100 CST] 0000002a com.ibm.ws.kernel.feature.internal.FeatureManager A CWWKF0011I: The server xPression is ready.",
        "[12/15/26, 10:00:02:200 CST] 0000004a org.quartz.core.JobRunShell E Job DEFAULT.JobBatchRunSL threw an unhandled Exception: 6017",
        "[12/15/26, 10:00:02:210 CST] 0000004a com.ibm.ws.naming E CWNEN1000E: A JNDI operation on a java:comp/env name cannot be completed because the current thread is not associated with a Java Enterprise Edition application component.",
        "[12/15/26, 11:00:02:200 CST] 0000004b org.quartz.core.JobRunShell E Job DEFAULT.JobBatchRunSL threw an unhandled Exception: 6017",
        "[12/15/26, 11:05:00:000 CST] 0000004c com.docscience.batch I corrBatchJob called from IBM i, batch COR",
        "[12/15/26, 11:06:00:000 CST] 0000004c com.docscience.batch E java.lang.NoClassDefFoundError: org/jdom/Element",
        "[12/15/26, 11:07:00:000 CST] 0000004c com.docscience.sql E String or binary data would be truncated in table 'DOC_HDR', column 'ADDR1'.",
        "[12/15/26, 11:08:00:000 CST] 0000004d com.ibm.ws.logging.internal.impl.IncidentImpl I FFDC1015I: An FFDC Incident has been created",
        ""]), encoding="utf-8")
    (lib / "http_access.log").write_text("\n".join([
        '10.1.2.3 - - [15/Dec/2026:10:01:00 -0600] "POST /xPressionSupport/services/Publish HTTP/1.1" 200 512',
        '10.1.2.3 - - [15/Dec/2026:10:02:00 -0600] "POST /xPressionSupport/services/Publish HTTP/1.1" 401 0',
        '10.1.2.4 - - [15/Dec/2026:10:03:00 -0600] "POST /xPressionSupport/services/Publish HTTP/1.1" 403 0',
        ""]), encoding="utf-8")
    jobs = d("logs", "jobs")
    for job, per in (("J100", 2), ("J200", 9)):
        t0, lines = dt.datetime(2026, 12, 15, 10 if job == "J100" else 14, 0, 0), []
        for k in range(1, 7):
            s = t0 + dt.timedelta(seconds=(k - 1) * per)
            e = s + dt.timedelta(seconds=per - (1 if job == "J100" else 0))
            tm = f"T00{(k % 3) + 1}"
            lines.append(f"{s:%Y-%m-%d %H:%M:%S} INFO job={job} doc=D{k:03d} template={tm} started")
            lines.append(f"{e:%Y-%m-%d %H:%M:%S} INFO job={job} doc=D{k:03d} template={tm} completed")
        (jobs / f"Job_{job}.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (d("logs", "postbatch") / "Post_Batch_20261209.log").write_text("\n".join([
        "2026-12-09 18:00:00 Post_Batch.bat starting",
        "2026-12-09 18:00:01 robocopy D:\\Shared\\xPression\\Publish\\output \\devpfish02\\data\\Output\\policy *.pdf",
        "2026-12-09 18:00:02 robocopy exit code 16",
        "2026-12-09 18:00:03 D:\\Shared\\xPression\\CustomerData\\Policy.XML not found",
        "2026-12-09 18:00:04 java.lang.ClassNotFoundException: org.jdom.input.SAXBuilder",
        ""]), encoding="utf-8")

    # job history in the TIMINGS.md section 5 shape
    with (d("jobhistory") / "prod46_jobhistory.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["JOB_ID", "DOCUMENT_ID", "TEMPLATE", "START_TIME", "END_TIME", "RECORDS"])
        for job, base, per in (("P100", dt.datetime(2026, 12, 1, 2, 0), 3), ("P200", dt.datetime(2026, 12, 2, 2, 0), 4)):
            for k in range(1, 9):
                s = base + dt.timedelta(seconds=(k - 1) * per)
                w.writerow([job, f"D{k:03d}", f"T00{(k % 3) + 1}", f"{s:%Y-%m-%d %H:%M:%S}",
                            f"{s + dt.timedelta(seconds=per):%Y-%m-%d %H:%M:%S}", 1])
    (root / "deploys.csv").write_text("start,end,label\n2026-12-15 13:50:00,2026-12-15 14:10:00,P04 hotfix\n",
                                      encoding="utf-8")

    # PFISH-like folders: complete, archived_no_output, output_no_archive, stuck_in_input, waiting
    inp, arc, out = d("pfish", "input"), d("pfish", "archive"), d("pfish", "output")
    for k in ("POL001", "POL002"):
        (arc / f"{k}.xml").write_text("<x/>"); (out / f"{k}.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    (arc / "POL003.xml").write_text("<x/>")
    (out / "POL004.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
    stuck = inp / "POL005.xml"; stuck.write_text("<x/>")
    old = (dt.datetime.now() - dt.timedelta(hours=3)).timestamp(); os.utime(stuck, (old, old))
    (inp / "POL006.xml").write_text("<x/>")

    # Jira export with a Status column
    with (d("jira") / "core_technology_mock.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Key", "Issue Type", "Parent", "Summary", "Status", "Assignee", "Due date"])
        for key, typ, summ, st, who in [
            ("CORE-707", "Task", "Unattended scheduling", "Open", ""), ("CORE-710", "Task", "Post-batch scripts", "Open", ""),
            ("CORE-714", "Task", "TEST performance and exit", "In Progress", "Michael Lowenstein"),
            ("CORE-764", "Defect", "SQL truncation", "Open", ""), ("CORE-770", "Defect", "Policy Print batch failing", "Open", ""),
            ("CORE-789", "Bug", "xPression QA", "Open", "")]:
            w.writerow([key, typ, "CORE-544", summ, st, who, "2026-12-31"])

    n = sum(1 for _ in root.rglob("*") if _.is_file())
    print(f"mock data: {n} files under {root} (synthetic, seed {SEED})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
