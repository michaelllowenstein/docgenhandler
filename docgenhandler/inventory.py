"""Import a CCM repository document list and turn it into a working inventory.

Input is any CSV export of the repository's document table (for xPression, a
query of the document list as the client's DBA or admin provides it). Column
names, null tokens and naming conventions are configurable, so the same code
works for other CCM repositories.

What it produces (all derived, nothing is sent anywhere):
  documents.csv   every row + role, family, change refs, jurisdiction, flags, reason
  families.csv    one row per family (base name) with its production doc and copies
  inventory.csv   tracker-ready rows for documents classified as production
  profile.md      onboarding brief: counts, data-quality findings, questions
  profile.json    the same numbers for scripts

Classification is a heuristic over document names. Every row carries the rule
that decided it, so a reviewer can overrule it; it is a starting point for the
scope conversation with the client, not a scope decision.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

ROLES = ["production", "variant", "backup", "test", "invalid"]


@dataclass
class Profile:
    """Column mapping and naming rules. Override any field from [inventory] in rules.toml."""
    id: str = "DOCUMENT_ID"
    name: str = "NAME"
    category: str = "CATEGORY_NAME"
    modified: str = "LAST_MODIFIED_TIME"
    kind: str = "DOC_KIND"
    checked_out: str = "CHECKED_OUT_BY"
    flags: list[str] = field(default_factory=lambda: ["NEEDS_COMPILE", "NEEDS_MIGRATION"])
    null_tokens: list[str] = field(default_factory=lambda: ["NULL", "null", "(null)", ""])
    sentinel_ids: list[str] = field(default_factory=lambda: ["0"])
    # Ordered: the first matching rule decides the role.
    test_patterns: list[str] = field(default_factory=lambda: [
        r"(?i)(?<!at)(?<!la)(?<!con)test(?!at|ament|im)", r"(?i)demo", r"(?i)\btemp\b", r"(?i)^temp$", r"(?i)sandbox", r"(?i)\bsample\b",
    ])
    backup_patterns: list[str] = field(default_factory=lambda: [
        r"(?i)back\s*-?up", r"(?i)before", r"(?i)pre-?ny", r"(?i)[\s_-]pre\b", r"(?i)[\s_-]pre-",
        r"(?i)[\s_-]old\b", r"(?i)copy\d*", r"(?i)[\s_-]save\b", r"(?i)[\s_-]prior\b",
        r"\d{1,2}[-/]\d{1,2}[-/]\d{2,4}", r"(?<!\d)\d{8}(?!\d)",
    ])
    variant_patterns: list[str] = field(default_factory=lambda: [
        r"(?i)[\s_-]new\b", r"(?i)[\s_-]with\b", r"(?i)[\s_-]without\b", r"(?i)[\s_-]after\b",
        r"(?i)[\s_-]includes\b",
    ])
    # Applied in order to derive the family (base) name.
    base_strip: list[str] = field(default_factory=lambda: [
        r"\s+-\s+.*$",
        r"(?i)[\s_-]+(back\s*-?up|before|pre-?ny|pre\b|pre-|new\b|with\b|without\b|old\b|save\b|temp\b|"
        r"after\b|includes\b|prior\b).*$",
        r"(?i)back\s*-?up.*$",
        r"(?i)copy\w*$",
        r"[-_]\d{1,2}[-/]\d{1,2}[-/]\d{2,4}$",
    ])
    change_ref: str = r"\b([A-Z][A-Z0-9]{1,9})[-_](\d{2,7})\b|\b([A-Z]{2,6})(\d{6,})\b"
    jurisdiction: dict[str, str] = field(default_factory=lambda: {
        "NY": r"(?i)(?<![a-z])ny(?![a-z])|new york|pre-?ny",
    })
    full_timestamp: str = r"^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$|^\d{1,2}/\d{1,2}/\d{2,4} \d{1,2}:\d{2}"


def load_profile(data: dict | None) -> Profile:
    p = Profile()
    for key, value in (data or {}).items():
        if not hasattr(p, key):
            raise ValueError(f"[inventory] unknown key: {key}")
        setattr(p, key, value)
    return p


def _clean(value: str | None, p: Profile) -> str:
    v = (value or "").strip()
    return "" if v in p.null_tokens else v


def slug(name: str) -> str:
    return re.sub(r"[^A-Z0-9]+", "_", name.upper()).strip("_") or "UNNAMED"


def base_name(name: str, p: Profile) -> str:
    """First strip rule that changes the name wins, so 'A_OLD_NEW - Before X' keeps 'A_OLD_NEW'."""
    base = name.strip()
    for pattern in p.base_strip:
        stripped = re.sub(pattern, "", base).strip(" -_")
        if stripped and stripped != base:
            return stripped
    return base


def classify(name: str, base: str, p: Profile) -> tuple[str, str]:
    """Return (role, reason). Reason names the rule so a human can overrule it."""
    if not name:
        return "invalid", "empty name"
    for pat in p.test_patterns:
        if re.search(pat, name):
            return "test", f"test pattern {pat}"
    for pat in p.backup_patterns:
        if re.search(pat, name):
            return "backup", f"backup pattern {pat}"
    for pat in p.variant_patterns:
        if re.search(pat, name):
            return "variant", f"variant pattern {pat}"
    if base.casefold() != name.casefold():
        return "variant", "suffix after base name"
    return "production", "plain name"


_DATE = re.compile(r"(?<!\d)(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})(?!\d)|(?<!\d)(\d{2})(\d{2})(\d{4})(?!\d)")


def snapshot_date(name: str) -> str:
    m = _DATE.search(name)
    if not m:
        return ""
    mo, d, y = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5), m.group(6))
    year = int(y) + (2000 if len(y) == 2 else 0)
    try:
        return dt.date(year, int(mo), int(d)).isoformat()
    except ValueError:
        return ""


def change_refs(name: str, p: Profile, base: str = "") -> list[str]:
    """Ticket keys like MSR-2774. Searched only in the suffix after the base name,
    so document codes such as LIFE_27228 are never mistaken for tickets."""
    tail = name[len(base):] if base and name.startswith(base) and name != base else name
    refs = []
    for m in re.finditer(p.change_ref, tail):
        key, num = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        refs.append(f"{key}-{num}")
    return refs


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def analyze(rows: list[dict], p: Profile) -> dict:
    if not rows:
        raise ValueError("Document list is empty")
    missing = [c for c in (p.id, p.name) if c not in rows[0]]
    if missing:
        raise ValueError(f"Columns not found: {missing}. Header is {list(rows[0])}; map them in [inventory].")
    docs, quality = [], []
    seen_ids, seen_names = Counter(), Counter()
    timestamps_ok = 0
    for raw in rows:
        did = _clean(raw.get(p.id), p)
        name = _clean(raw.get(p.name), p)
        base = base_name(name, p) if name else ""
        role, reason = classify(name, base, p)
        if did in p.sentinel_ids:
            role, reason = "invalid", f"sentinel id {did}"
        seen_ids[did] += 1
        seen_names[name.casefold()] += 1
        modified = _clean(raw.get(p.modified), p)
        if modified and re.search(p.full_timestamp, modified):
            timestamps_ok += 1
        doc = {
            "document_id": did, "name": name, "category": _clean(raw.get(p.category), p),
            "role": role, "reason": reason, "family": base, "template_id": slug(base) if base else "",
            "change_refs": ";".join(change_refs(name, p, base)), "snapshot_date": snapshot_date(name),
            "jurisdiction": ";".join(k for k, pat in p.jurisdiction.items() if re.search(pat, name)),
            "modified": modified, "checked_out_by": _clean(raw.get(p.checked_out), p),
        }
        for f in p.flags:
            doc[f.lower()] = _clean(raw.get(f), p)
        docs.append(doc)

    families: dict[str, dict] = {}
    for d in docs:
        if d["role"] == "invalid":
            continue
        key = d["family"].casefold()
        fam = families.setdefault(key, {
            "family": d["family"], "template_id": d["template_id"], "categories": set(), "production": [],
            "variant": [], "backup": [], "test": [], "change_refs": set(), "jurisdiction": set(),
            "flags": defaultdict(int), "latest_snapshot": "",
        })
        fam[d["role"]].append(d)
        fam["categories"].add(d["category"])
        fam["change_refs"].update(r for r in d["change_refs"].split(";") if r)
        fam["jurisdiction"].update(j for j in d["jurisdiction"].split(";") if j)
        for f in p.flags:
            if d[f.lower()] == "1":
                fam["flags"][f.lower()] += 1
        fam["latest_snapshot"] = max(fam["latest_snapshot"], d["snapshot_date"])
    for d in docs:
        fam = families.get(d["family"].casefold())
        d["family_size"] = sum(len(fam[r]) for r in ROLES[:4]) if fam else 0
    # A production-looking name that extends another family's name (X_JEN, XCertOnly,
    # X_B, XNY) may be a personal copy, a variant or a distinct document. Flag, don't guess.
    bases = sorted((f["family"] for f in families.values()), key=len, reverse=True)
    for d in docs:
        d["possible_copy_of"] = ""
        if d["role"] != "production":
            continue
        for b in bases:
            if len(b) >= 4 and len(d["name"]) > len(b) and d["name"].casefold().startswith(b.casefold()):
                d["possible_copy_of"] = b
                break

    # ---- data quality
    n = len(docs)
    invalid = [d for d in docs if d["role"] == "invalid"]
    if invalid:
        quality.append(f"{len(invalid)} placeholder or empty row(s): ids {', '.join(d['document_id'] for d in invalid)}")
    dup_ids = [i for i, c in seen_ids.items() if c > 1 and i]
    if dup_ids:
        quality.append(f"duplicate document ids: {', '.join(dup_ids[:10])}")
    dup_names = [nm for nm, c in seen_names.items() if c > 1 and nm]
    if dup_names:
        quality.append(f"{len(dup_names)} names repeat (case-insensitive), e.g. {dup_names[0]}")
    with_ts = sum(1 for d in docs if d["modified"])
    if with_ts and timestamps_ok < with_ts:
        sample = next(d["modified"] for d in docs if d["modified"])
        quality.append(f"{with_ts - timestamps_ok} of {with_ts} modified timestamps have no date (e.g. '{sample}'); "
                       "the export was probably opened and re-saved in a spreadsheet. Ask for a fresh CSV with ISO dates.")
    cats = Counter(d["category"] for d in docs if d["role"] != "invalid")
    rare = [c for c, k in cats.items() if k == 1]
    if rare:
        quality.append(f"categories used by one document only: {', '.join(c or '(empty)' for c in rare)}")
    if all(not d["checked_out_by"] for d in docs) and p.checked_out in rows[0]:
        quality.append(f"{p.checked_out} is empty for every row: nothing is checked out, or the column is not populated")
    for f in p.flags:
        values = Counter(d[f.lower()] for d in docs)
        odd = [v for v in values if v not in ("0", "1")]
        if odd:
            quality.append(f"{f} has values other than 0/1: {odd}")
    orphans = [f for f in families.values() if not f["production"]]
    multi = [f for f in families.values() if len(f["production"]) > 1]

    roles = Counter(d["role"] for d in docs)
    flag_matrix = Counter(tuple(d[f.lower()] for f in p.flags) for d in docs if d["role"] != "invalid")
    prod_flags = Counter(tuple(d[f.lower()] for f in p.flags) for d in docs if d["role"] == "production")
    ref_keys = Counter(r.split("-")[0] for d in docs for r in d["change_refs"].split(";") if r)
    summary = {
        "schema": "docgenplus.inventory/1",
        "documents": n,
        "roles": {r: roles.get(r, 0) for r in ROLES},
        "categories": dict(cats.most_common()),
        "families": len(families),
        "families_without_production_doc": len(orphans),
        "families_with_several_production_docs": len(multi),
        "flags": [f.lower() for f in p.flags],
        "flag_matrix_all": {"/".join(k): v for k, v in flag_matrix.most_common()},
        "flag_matrix_production": {"/".join(k): v for k, v in prod_flags.most_common()},
        "change_ref_projects": dict(ref_keys.most_common()),
        "jurisdiction_tagged": dict(Counter(j for d in docs for j in d["jurisdiction"].split(";") if j)),
        "largest_families": [(f["family"], sum(len(f[r]) for r in ROLES[:4]))
                             for f in sorted(families.values(), key=lambda f: -sum(len(f[r]) for r in ROLES[:4]))[:10]],
        "quality": quality,
    }
    return {"documents": docs, "families": families, "orphans": orphans, "summary": summary, "profile": p}


def _family_rows(result: dict) -> list[dict]:
    p = result["profile"]
    rows = []
    for f in sorted(result["families"].values(), key=lambda f: f["family"].casefold()):
        prod = f["production"]
        rows.append({
            "family": f["family"], "template_id": f["template_id"],
            "category": ";".join(sorted(c for c in f["categories"] if c)),
            "production_ids": ";".join(d["document_id"] for d in prod),
            "variants": len(f["variant"]), "backups": len(f["backup"]), "tests": len(f["test"]),
            **{fl.lower(): f["flags"].get(fl.lower(), 0) for fl in p.flags},
            "jurisdiction": ";".join(sorted(f["jurisdiction"])),
            "change_refs": ";".join(sorted(f["change_refs"])), "latest_snapshot": f["latest_snapshot"],
        })
    return rows


def _write(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        if not rows:
            fh.write("")
            return
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def profile_md(result: dict, source: str) -> str:
    s, p = result["summary"], result["profile"]
    r = s["roles"]
    flags = s["flags"]
    lines = [
        f"# Document list profile: {Path(source).name}", "",
        f"{s['documents']} rows group into {s['families']} families. By name, {r['production']} look like "
        f"production documents, {r['backup']} like backups or snapshots, {r['variant']} like alternate versions, "
        f"{r['test']} like test documents and {r['invalid']} are placeholders. Treat this as a draft scope to confirm "
        "with the client, not a decision.", "",
        "| Role | Documents |", "| --- | --- |", *[f"| {k} | {v} |" for k, v in r.items()], "",
        "## Categories", "", "| Category | Documents |", "| --- | --- |",
        *[f"| {c or '(empty)'} | {k} |" for c, k in s["categories"].items()], "",
        f"## Flags ({' / '.join(flags)})", "",
        "| Values | All documents | Production only |", "| --- | --- | --- |",
        *[f"| {k} | {v} | {s['flag_matrix_production'].get(k, 0)} |" for k, v in s["flag_matrix_all"].items()], "",
        "Confirm what each flag means in this repository before using it to plan work.", "",
        "## Largest families (most copies kept)", "", "| Family | Documents |", "| --- | --- |",
        *[f"| {fam} | {k} |" for fam, k in s["largest_families"]], "",
        f"{s['families_without_production_doc']} families have no plainly named production document in this list, "
        f"and {s['families_with_several_production_docs']} have more than one.", "",
        "## Change references found in names", "",
        ", ".join(f"{k} ({v})" for k, v in s["change_ref_projects"].items()) or "none", "",
        "Jurisdiction tags: " + (", ".join(f"{k} ({v})" for k, v in s["jurisdiction_tagged"].items()) or "none"), "",
        "## Data quality", "", *([f"- {q}" for q in s["quality"]] or ["- no issues found"]), "",
        "## Production names that extend another family (confirm: copy, variant or distinct document)", "",
        *([f"- {d['name']} extends {d['possible_copy_of']}" for d in result["documents"] if d.get("possible_copy_of")]
          or ["- none"]), "",
        "## Families without a production document", "",
        *([f"- {f['family']} ({len(f['backup'])} backups, {len(f['variant'])} variants, {len(f['test'])} tests)"
           for f in sorted(result["orphans"], key=lambda f: f["family"].casefold())] or ["- none"]),
    ]
    return "\n".join(lines) + "\n"


def write_outputs(result: dict, out: Path, source: str) -> None:
    if out.exists():
        raise FileExistsError(f"Output directory exists: {out}")
    out.mkdir(parents=True)
    p = result["profile"]
    _write(out / "documents.csv", result["documents"])
    _write(out / "families.csv", _family_rows(result))
    inv = []
    for d in result["documents"]:
        if d["role"] == "production":
            inv.append({
                "template_id": d["template_id"], "name": d["name"], "family": d["category"],
                "data_sources": "", "channels": "", "owner": "", "priority": "", "signoff": "",
                "notes": f"possible copy of {d['possible_copy_of']}" if d["possible_copy_of"] else "",
                "document_id": d["document_id"],
                **{f.lower(): d[f.lower()] for f in p.flags},
            })
    _write(out / "inventory.csv", inv)
    (out / "profile.md").write_text(profile_md(result, source), encoding="utf-8")
    (out / "profile.json").write_text(json.dumps(result["summary"], indent=2) + "\n", encoding="utf-8")
