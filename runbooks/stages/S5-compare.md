# S5 Compare

**Exit evidence:** a comparison report against the baseline for every rendered case, kept under `reports/` and referenced in the matrix.

## Steps

1. Check the baseline has not changed since it was sealed:

   ```
   dgh pf manifest check engagements/aaalife/corpus/baseline reports/baseline-manifest.json
   ```

2. Compare the whole wave:

   ```
   dgh compare engagements/aaalife/corpus/baseline engagements/aaalife/corpus/candidate --out reports/wave1-compare
   dgh pf verify engagements/aaalife/corpus/baseline engagements/aaalife/corpus/candidate -r reports/wave1-verify
   ```

   `compare` (from docgenplus) works per template folder: XML with the masks in `rules.toml` (GUID, point-of-print date, next debit date), PDF text, page count and optional raster. `pf verify` (from xpkit) adds pairing by name rules, page counts (VF006), fonts (VF007), index fields (VF003) and job summaries (VF004).

3. Read the summary first, then only the templates that differ. For one document:

   ```
   dgh pf diff baseline.xml candidate.xml
   ```

4. Keep the report folder. It is the evidence reference for S6 and S7.

## Interpreting a difference

| Difference | Usually |
|---|---|
| Value only in GUID, print date, run IDs | should be masked; add to `rules.toml` / `preflight.toml` `[diff]`, rerun |
| Missing repeat items or extra blank rows | template repeat or conditional logic (zero/one/many check) |
| Truncated field | field length in template, print profile or SQL column (see the SQL truncation signature in logscan) |
| Page count or font change only | render settings or font install on the 23.4 server |
| Everything different | wrong baseline, wrong template version or wrong fixture: recheck the pairing |

## Done when

Every rendered case has a report path in `evidence_reference`.
