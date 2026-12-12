# E2 Rehearsal gate

**Exit evidence:** `reports/gate-rehearsal-*/summary.json` shows every stage ran on synthetic data, and the injected defects were found. Run it after any toolkit change and before using the toolkit for client evidence on a new machine.

The gate runs six stages: doctor, corpus (synthetic baseline plus injected rehearsal candidate), pre-flight, parity compare, tracker status, and the rehearsal defect register check.

```
dgh gate --count 100 --seed 1 --inject 21
```

Read the summary:

- `preflight.by_code` should show the injected codes (XP001 control characters, XP010 schema, XP012 field, XP014 length, XP020 rule). XP014 on every document is the real Scanline length (63 vs 50) copied from the masked sample; it disappears once the limit is confirmed or the field is fixed.
- `compare` lists templates with differences. Every injected template should differ; T001 (the masked sample) is protected and should not.
- `worst exit code: 2` here means the compare stage met the deliberately unparseable files. That is expected in a rehearsal.

A real gate (`dgh gate --real`) runs the same stages on `corpus/baseline` and `corpus/candidate` with no injection.

## Drill: 48-template triage practice

```
dgh data lab-round reports/lab --count 48 --seed 1
```

Triage every non-PASS ID into a category in `reports/lab/answers/my_diagnosis.csv` (`id,category`), then score yourself:

```
dgh data score reports/lab/answers/mutation_log.json reports/lab/answers/my_diagnosis.csv --minutes 40
```

The score gives accuracy, missed and wrong-category IDs, and minutes per defect. Useful for onboarding the two internal developers to the comparison output.
