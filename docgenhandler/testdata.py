"""Test data preparation.

  synth    clone the structure of a real (masked) export into N synthetic documents:
           pseudonymised parties, jittered money, varied jurisdictions, varied repeat
           counts. Output OUT/T001/policy.xml .. plus OUT.manifest.csv.
  inject   mutate a copy of a corpus into the shapes of the open CORE-5xx/7xx defects.
           The rehearsal register and answer key go beside the corpus, never into the
           engagement tracker, so rehearsal defects never count as client defects.
  scenarios  zero / one / many variants of one repeating section for a single fixture
           (the T-046 style retest set: zero, one and multiple items).
  lab      the docgen-profiler drill: 48 XSL templates in 6 families, a hidden-answer
           defect injector over 6 categories, and a scorer for your triage.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import random
import re
import shutil
from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from lxml import etree

from . import preflight

# Families tracked in Jira under CORE-544 output validation.
FAMILIES = [
    ("Policy_Print", "POL", "CORE-592"),
    ("Annual_Statement", "ANN", "CORE-594"),
    ("Application", "APP", "CORE-669"),
    ("FMV", "FMV", "CORE-591"),
    ("Optional_Paragraph", "OPT", "CORE-595"),
]
STATES = {"MI": "Michigan", "OH": "Ohio", "IN": "Indiana", "IL": "Illinois", "CA": "California",
          "NY": "New York", "TX": "Texas", "FL": "Florida", "PA": "Pennsylvania", "KY": "Kentucky"}
CITIES = ["Livonia", "Dearborn", "Novi", "Troy", "Columbus", "Dayton", "Fresno", "Austin", "Tampa", "Erie"]

# Mask rules for the Print_Request shape. Also used by preflight.toml.
PRINT_REQUEST_MASK = [
    {"xpath": "//Full_Name", "as": "name"},
    {"xpath": "//Insured_Name", "as": "name"},
    {"xpath": "//Requester_Name", "as": "name"},
    {"xpath": "//First_Name", "as": "name"},
    {"xpath": "//Last_Name", "as": "name"},
    {"xpath": "//Address_Line_1", "as": "street"},
    {"xpath": "//Address_Line_2", "as": "hash"},
    {"xpath": "//Policy_Number", "as": "digits"},
    {"xpath": "//Member_Number", "as": "digits"},
    {"xpath": "//Work_Phone", "as": "digits"},
    {"xpath": "//Client_Number", "as": "hash"},
    {"xpath": "//Requestor_Id", "as": "hash"},
    {"xpath": "//DOB", "as": "date"},
    {"xpath": "//Date_Of_Birth", "as": "date"},
    {"xpath": "//Scanline", "as": "digits"},
    {"xpath": "//Zip[not(ancestor::Company_Information)]", "as": "digits"},
]
MONEY = re.compile(r"^-?\d*\.\d{2,5}$")


def _money(value: str, factor: float) -> str:
    places = len(value.split(".")[1])
    q = Decimal(1).scaleb(-places)
    v = (Decimal(value or "0") * Decimal(str(factor))).quantize(q, rounding=ROUND_HALF_UP)
    s = format(v, "f")
    return s[1:] if value.startswith(".") and s.startswith("0.") else s


def synth_document(sample: etree._ElementTree, idx: int, seed: int, salt: str) -> tuple[etree._ElementTree, dict]:
    """One synthetic document shaped exactly like the sample."""
    rng = random.Random(f"{seed}:{idx}")
    tree = deepcopy(sample)
    preflight.mask_tree(tree, PRINT_REQUEST_MASK, f"{salt}:{seed}:{idx}", {})
    family, prefix, story = FAMILIES[(idx - 2) % len(FAMILIES)]
    tid = f"T{idx:03d}"
    factor = round(rng.uniform(0.6, 1.6), 3)
    state = rng.choice(list(STATES))
    guid = f"{rng.randint(4000000000, 4999999999)}__{rng.randint(100000, 999999)}____"
    for el in tree.iter():
        if not isinstance(el.tag, str) or len(el):
            continue
        tag, text = el.tag, el.text or ""
        if tag == "GUID":
            el.text = guid
        elif tag == "Letter_Code":
            el.text = f"{prefix}_{tid}"
        elif tag in ("Jurisdiction", "Issue_State") or (tag == "State" and el.getparent().tag != "Company_Information"):
            el.text = state
        elif tag in ("Jurisdiction_Desc", "Issue_State_Desc") or (tag == "State_Desc" and el.getparent().tag != "Company_Information"):
            el.text = STATES[state]
        elif tag == "City" and el.getparent().tag != "Company_Information":
            el.text = rng.choice(CITIES)
        elif tag == "CSZ" and el.getparent().tag != "Company_Information":
            city = el.getparent().findtext("City") or rng.choice(CITIES)
            el.text = f"{city}, {state} {el.getparent().findtext('Zip') or ''}".strip()
        elif MONEY.match(text.strip()) and "Percentage" not in tag and "Index" not in tag:
            el.text = _money(text.strip(), factor)
    # vary the repeating Policy_Table count so cardinality differences are exercised
    tables = tree.find(".//Policy_Tables")
    if tables is not None and len(tables) > 1:
        keep = rng.choice([1, 2, len(tables) // 2, len(tables)])
        for extra in list(tables)[keep:]:
            tables.remove(extra)
    meta = {"template_id": tid, "family": family, "letter_code": f"{prefix}_{tid}", "jira_story": story,
            "state": state, "policy_tables": len(tables) if tables is not None else 0}
    return tree, meta


def synth(sample: Path, out: Path, count: int, seed: int = 1, salt: str = "docgenhandler-synthetic",
          include_sample_as_t001: bool = True) -> dict:
    if out.exists():
        raise FileExistsError(f"{out} exists; synth writes a new folder (delete it or pick another --out)")
    src = etree.parse(str(sample), preflight.secure_parser(remove_blank_text=False))
    out.mkdir(parents=True)
    rows = []
    if include_sample_as_t001:
        d = out / "T001"
        d.mkdir()
        shutil.copy(sample, d / "policy.xml")
        rows.append({"template_id": "T001", "family": "Policy_Print", "letter_code":
                     src.findtext(".//Letter_Code") or "", "jira_story": "CORE-592", "state":
                     src.findtext(".//Jurisdiction") or "", "policy_tables": len(src.findall(".//Policy_Table")),
                     "source": f"sample {sample.name}"})
    for i in range(2 if include_sample_as_t001 else 1, count + 1):
        tree, meta = synth_document(src, i, seed, salt)
        d = out / meta["template_id"]
        d.mkdir()
        tree.write(str(d / "policy.xml"), xml_declaration=True, encoding="UTF-8")
        rows.append({**meta, "source": f"synthetic from {sample.name} seed {seed}"})
    manifest = out.parent / f"{out.name}.manifest.csv"
    with manifest.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return {"documents": len(rows), "out": str(out), "manifest": str(manifest)}


# ----------------------------------------------------------------------------- inject

# (root_cause, jira_ref, severity, mutator, observed, expected)
MUTATIONS = [
    ("compile_failure", "CORE-730", "critical", "break_xml_wellformedness",
     "Document raises a parse exception (unescaped '&' in Letter_Code). Shape of the Policy Print batch "
     "nested exception (CORE-730, also cited by CORE-770).",
     "Document parses and composes without error, as on the 4.6 SP1 baseline."),
    ("field_mapping", "CORE-731", "high", "overflow_scanline",
     "Scanline exceeds the printer's 50-character limit after a mapping change.",
     "Scanline stays within 50 characters."),
    ("field_mapping", "CORE-764", "high", "overflow_schema_field",
     "Letter_Code exceeds the repository column length (SQL data truncation on write).",
     "Field values stay within the repository schema's column length."),
    ("conditional_logic", "CORE-748", "high", "drop_optional_rider",
     "Riders section empty although the plan calls for rider paragraphs.",
     "Optional rider paragraphs render whenever the plan calls for them."),
    ("rounding_precision", "CORE-711", "medium", "shift_rounding",
     "A premium amount differs from the baseline by one cent for the same input.",
     "Premium figures match the baseline to the cent."),
    ("encoding_locale", "CORE-592", "medium", "mangle_encoding",
     "Party name contains a mis-decoded byte sequence (UTF-8 read as Latin-1).",
     "Name fields render the original characters."),
    ("data_source", "CORE-709", "high", "missing_required_party",
     "Insured block missing from the export.",
     "Every Print_Request carries its Insured block."),
    ("namespace_drift", "CORE-706", "medium", "wrap_unexpected_namespace",
     "Print_Request wrapped in an unexpected default namespace; unqualified XPaths stop matching.",
     "Export keeps the unqualified namespace of the 4.6 SP1 baseline."),
]


def break_xml_wellformedness(text: str, rng) -> str | None:
    return text.replace("<Letter_Code>", "<Letter_Code>R&D ", 1) if "<Letter_Code>" in text else None


def overflow_scanline(text: str, rng) -> str | None:
    m = re.search(r"(<Scanline>)(\d+)(</Scanline>)", text)
    return None if not m else text[:m.start()] + m.group(1) + m.group(2) + "9" * 45 + m.group(3) + text[m.end():]


def overflow_schema_field(text: str, rng) -> str | None:
    m = re.search(r"(<Letter_Code>)([^<]*)(</Letter_Code>)", text)
    if not m:
        return None
    inflated = (m.group(2) + "_EXCEEDS_SCHEMA_DEFINED_COLUMN_LENGTH") * 3
    return text[:m.start()] + m.group(1) + inflated + m.group(3) + text[m.end():]


def drop_optional_rider(text: str, rng) -> str | None:
    if not re.search(r"<Riders>\s*<", text):
        return None
    return re.sub(r"<Riders>.*?</Riders>", "<Riders/>", text, count=1, flags=re.S)


def shift_rounding(text: str, rng) -> str | None:
    m = re.search(r"<(Annual_Premium(?:_Base)?|Modal_Premium)>(\d+)\.(\d{2})</\1>", text)
    if not m:
        return None
    tag, whole, cents = m.group(1), m.group(2), int(m.group(3))
    new = f"<{tag}>{whole}.{(cents + 1) % 100:02d}</{tag}>"
    return text[:m.start()] + new + text[m.end():]


def mangle_encoding(text: str, rng) -> str | None:
    m = re.search(r"(<Full_Name>)([^<]+)(</Full_Name>)", text)
    if not m:
        return None
    mangled = (m.group(2) + " Müller").encode("utf-8").decode("latin-1")
    return text[:m.start()] + m.group(1) + mangled + m.group(3) + text[m.end():]


def missing_required_party(text: str, rng) -> str | None:
    return re.sub(r"<Insured>.*?</Insured>", "", text, count=1, flags=re.S) if "<Insured>" in text else None


def wrap_unexpected_namespace(text: str, rng) -> str | None:
    if not re.search(r"<Print_Request[ >]", text):
        return None
    return re.sub(r"<Print_Request(?=[ >])", '<Print_Request xmlns="urn:aaalife:xpression:candidate"', text, count=1)


MUTATORS = {f.__name__: f for f in (break_xml_wellformedness, overflow_scanline, overflow_schema_field,
                                    drop_optional_rider, shift_rounding, mangle_encoding,
                                    missing_required_party, wrap_unexpected_namespace)}
REGISTER_COLS = ["id", "templates", "root_cause", "severity", "status", "found_in", "observed", "expected",
                 "remediation", "evidence", "fix_ref", "opened", "closed"]


def inject(src: Path, out: Path, count: int, seed: int = 7, protect: tuple[str, ...] = ("T001",)) -> dict:
    """Copy src corpus to out, mutate `count` documents. Writes out.rehearsal_defects.csv + out.answers.json."""
    if out.exists():
        raise FileExistsError(f"{out} exists")
    shutil.copytree(src, out)
    rng = random.Random(seed)
    ids = sorted(p.name for p in out.iterdir() if p.is_dir() and p.name not in protect)
    rng.shuffle(ids)
    rows, answers, skipped = [], [], []
    for i, tid in enumerate(ids[:count]):
        cause, ref, sev, fn, observed, expected = MUTATIONS[i % len(MUTATIONS)]
        f = next((out / tid).glob("*.xml"), None)
        if f is None:
            skipped.append(f"{tid}: no xml")
            continue
        text = f.read_text(encoding="utf-8")
        new = MUTATORS[fn](text, rng)
        if new is None:
            skipped.append(f"{tid}: {fn} found nothing to change")
            continue
        f.write_text(new, encoding="utf-8")
        answers.append({"id": tid, "category": cause, "mutation": fn, "modeled_on": ref})
        rows.append({"id": f"REH-{ref}-{tid}", "templates": tid, "root_cause": cause, "severity": sev,
                     "status": "open", "found_in": "rehearsal", "observed": observed, "expected": expected,
                     "remediation": "", "evidence": f"Synthetic rehearsal modeled on {ref}; injected by dgh data inject "
                     f"(seed {seed}). Not a client defect.", "fix_ref": "", "opened": dt.date.today().isoformat(),
                     "closed": ""})
    reg = out.parent / f"{out.name}.rehearsal_defects.csv"
    with reg.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=REGISTER_COLS)
        w.writeheader()
        w.writerows(rows)
    key = out.parent / f"{out.name}.answers.json"
    key.write_text(json.dumps({"seed": seed, "mutated": answers}, indent=2), encoding="utf-8")
    return {"mutated": len(answers), "skipped": skipped, "register": str(reg), "answers": str(key)}


# ----------------------------------------------------------------------------- scenarios

def scenarios(fixture: Path, repeat_xpath: str, out: Path, counts=(0, 1, 3)) -> list[Path]:
    """Zero / one / many copies of the first element matched by repeat_xpath (others removed)."""
    tree = etree.parse(str(fixture), preflight.secure_parser())
    items = tree.xpath(repeat_xpath)
    if not items or not isinstance(items[0], etree._Element):
        raise ValueError(f"{repeat_xpath} matches no element in {fixture}")
    out.mkdir(parents=True, exist_ok=True)
    written = []
    for n in counts:
        t = deepcopy(tree)
        found = t.xpath(repeat_xpath)
        parent, first = found[0].getparent(), deepcopy(found[0])
        pos = parent.index(found[0])
        for el in found:
            el.getparent().remove(el)
        for k in range(n):
            parent.insert(pos + k, deepcopy(first))
        dest = out / f"{fixture.stem}__{n}_items.xml"
        t.write(str(dest), xml_declaration=True, encoding="UTF-8")
        written.append(dest)
    return written


# ----------------------------------------------------------------------------- lab (docgen-profiler drill)

LAB_FAMILIES = ["policy_notice", "claim_confirmation", "billing_statement", "renewal_letter",
                "payment_receipt", "eligibility_notice"]
LAB_CATEGORIES = {"field_mapping": 7, "namespace": 4, "rounding": 2, "encoding": 2, "conditional": 3,
                  "xpath_compile": 4}
LAB_NAMES = ["Alex Rivera", "Priya Natarajan", "Søren Holm", "Chidi Okafor", "Mei Lin Tan", "Lukas Bauer",
             "Renée Dubois", "Grace Okonkwo", "Hiroshi Watanabe", "Camille Fontaine"]
LAB_XSL = """<?xml version="1.0" encoding="UTF-8"?>
<xsl:stylesheet version="1.0" xmlns:xsl="http://www.w3.org/1999/XSL/Transform">
  <!-- docgenhandler lab :: {family} variant {idx:02d} (template id {tid}) -->
  <xsl:output method="xml" indent="yes" encoding="UTF-8"/>
  <xsl:template match="/customer">
    <document type="{family}" templateId="{tid}">
      <recipient><xsl:value-of select="name"/></recipient>
      <policyNumber><xsl:value-of select="policy"/></policyNumber>
      <xsl:choose>
        <xsl:when test="state = 'CA' or state = 'NY' or state = 'WA'">
          <disclosure>State-specific regulatory disclosure applies for <xsl:value-of select="state"/>.</disclosure>
        </xsl:when>
        <xsl:otherwise><disclosure>Standard disclosure applies.</disclosure></xsl:otherwise>
      </xsl:choose>
      <xsl:choose>
        <xsl:when test="status = 'active'"><eligibility>eligible</eligibility></xsl:when>
        <xsl:otherwise><eligibility>not-eligible</eligibility></xsl:otherwise>
      </xsl:choose>
      <premium><xsl:value-of select="format-number(premium, '0.00')"/></premium>
    </document>
  </xsl:template>
</xsl:stylesheet>
"""
LAB_RECORD = """<?xml version="1.0" encoding="UTF-8"?>
<customer>
  <name>{name}</name>
  <policy>POL-{tid}</policy>
  <premium>{premium}</premium>
  <status>{status}</status>
  <state>{state}</state>
</customer>
"""


def lab_corpus(root: Path, seed: int = 42, per_family: int = 8) -> dict:
    rng = random.Random(seed)
    tdir, ddir = root / "templates" / "good", root / "data" / "good"
    tdir.mkdir(parents=True, exist_ok=True)
    ddir.mkdir(parents=True, exist_ok=True)
    n = 0
    for family in LAB_FAMILIES:
        for v in range(1, per_family + 1):
            n += 1
            tid = f"T{n:03d}"
            (tdir / f"{tid}_{family}.xsl").write_text(LAB_XSL.format(family=family, idx=v, tid=tid), encoding="utf-8")
            (ddir / f"{tid}_{family}.xml").write_text(LAB_RECORD.format(
                name=rng.choice(LAB_NAMES), tid=tid, premium=round(rng.uniform(42, 980), 2),
                status=rng.choice(["active", "lapsed", "pending", "cancelled"]),
                state=rng.choice(["CA", "NY", "TX", "FL", "IL", "WA", "OH"])), encoding="utf-8")
    return {"templates": n, "root": str(root)}


def _lab_mutate(cat: str, xsl: str, rec: str) -> tuple[str, str]:
    if cat == "field_mapping":
        return xsl, rec.replace("<policy>", "<policyNumber>").replace("</policy>", "</policyNumber>")
    if cat == "namespace":
        return xsl, rec.replace("<customer>", '<customer xmlns="urn:lab:unexpected-ns">')
    if cat == "rounding":
        return xsl.replace("format-number(premium, '0.00')", "format-number(premium, '0')"), rec
    if cat == "encoding":
        return xsl.replace('<xsl:output method="xml" indent="yes" encoding="UTF-8"/>',
                           '<xsl:output method="xml" indent="yes" encoding="ISO-8859-1"/>'), rec
    if cat == "conditional":
        return xsl.replace("status = 'active'", "status = 'inactive'"), rec
    if cat == "xpath_compile":
        return xsl.replace('select="policy"', 'select="policy["'), rec
    raise ValueError(cat)


def lab_inject(root: Path, count: int = 22, seed: int | None = None) -> dict:
    rng = random.Random(seed)
    tg, dg = root / "templates" / "good", root / "data" / "good"
    tc, dc = root / "templates" / "candidate", root / "data" / "candidate"
    for d in (tc, dc):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
    stems = sorted(p.stem for p in tg.glob("*.xsl"))
    victims = set(rng.sample(stems, min(count, len(stems))))
    pool = [c for c, k in LAB_CATEGORIES.items() for _ in range(k)]
    rng.shuffle(pool)
    while len(pool) < len(victims):
        pool.append(rng.choice(list(LAB_CATEGORIES)))
    log = []
    for stem in stems:
        xsl = (tg / f"{stem}.xsl").read_text(encoding="utf-8")
        rec = (dg / f"{stem}.xml").read_text(encoding="utf-8")
        if stem in victims:
            cat = pool.pop()
            xsl, rec = _lab_mutate(cat, xsl, rec)
            log.append({"id": stem.split("_")[0], "category": cat})
        (tc / f"{stem}.xsl").write_text(xsl, encoding="utf-8")
        (dc / f"{stem}.xml").write_text(rec, encoding="utf-8")
    ans = root / "answers" / "mutation_log.json"
    ans.parent.mkdir(exist_ok=True)
    ans.write_text(json.dumps({"seed": seed, "mutated": sorted(log, key=lambda x: x["id"])}, indent=2), encoding="utf-8")
    return {"mutated": len(log), "answers": str(ans)}


def score(answers: Path, diagnosis: Path, minutes: float | None = None) -> dict:
    truth = {m["id"]: m["category"] for m in json.loads(answers.read_text(encoding="utf-8"))["mutated"]}
    with diagnosis.open(encoding="utf-8-sig", newline="") as fh:
        diag = {r["id"].strip(): r["category"].strip() for r in csv.DictReader(fh)}
    correct = sorted(i for i in set(truth) & set(diag) if truth[i] == diag[i])
    wrong = sorted(i for i in set(truth) & set(diag) if truth[i] != diag[i])
    res = {"defects": len(truth), "flagged": len(diag), "correct": len(correct), "wrong_category": wrong,
           "missed": sorted(set(truth) - set(diag)), "false_positives": sorted(set(diag) - set(truth)),
           "accuracy": round(len(correct) / len(truth), 3) if truth else 0.0}
    if minutes:
        res["minutes"] = minutes
        res["minutes_per_defect"] = round(minutes / max(len(truth), 1), 2)
    return res
