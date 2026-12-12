# 02 Validate one template case

**Goal:** take one template version, one fixture and one workflow from PENDING to a recorded result with evidence. This is the loop you repeat all day. One matrix row = one template version x source/fixture x workflow x scenario.

## 0. Create the row before you run anything

```
dgh matrix add --template POL_TERM_NY --workflow batch --environment DEV ^
  --template-version 3 --source-system "Policy print batch" --fixture-id T014 ^
  --scenario "term policy, 3 riders, NY" --baseline-reference "corpus/baseline/T014" --owner Michael
```

(Use `\` instead of `^` for line breaks in WSL.) The command prints the new case ID, for example `C0007`.

If you do not have a baseline, add the row anyway and record it BLOCKED (step 5). Do not run and "eyeball" it.

## 1. Pre-flight the input

```
dgh pf validate corpus/candidate-inputs/T014.xml -r reports/T014-pf
```

Exit `0` means the input is well-formed, matches the XSD, and passes the field and business rules in `preflight.toml`. Exit `1` lists codes; `dgh pf explain XP014` tells you what a code means. Fix the fixture if the fixture is wrong; if the real data is wrong (for example the 63-character Scanline vs the 50-character limit), that is a finding: go to [03 Log a defect](03-log-defect.md).

## 2. Render on 23.4 DEV

Interactive: generate a preview in xResponse with the template version and record. Record template ID/version, record ID, timestamp with timezone, request ID.

Batch: follow [05 Batch intake](05-batch-intake-and-logs.md). Record the job ID.

Copy the output (PDF and any XML/index) to `engagements/aaalife/corpus/candidate/T014/`. The baseline lives in `corpus/baseline/T014/`.

## 3. Compare with the baseline

```
dgh compare corpus/baseline corpus/candidate --out reports/T014-compare
dgh pf verify corpus/baseline/T014 corpus/candidate/T014 -r reports/T014-verify
```

`compare` checks XML (with the masks in `rules.toml`), extracted PDF text and pages. `pf verify` adds page counts, fonts, index fields and job summaries (VF codes). For an XML-only question:

```
dgh pf diff corpus/baseline/T014/policy.xml corpus/candidate/T014/policy.xml
```

## 4. Decide

| What you see | Record |
|---|---|
| No differences after masks | PASS |
| Differences, all explained and accepted by the reviewer | APPROVED_DIFFERENCE, with who approved in `actual_result` |
| Any unexplained difference | FAIL plus a defect ID |
| Could not run (no baseline, no access, job owner unavailable) | BLOCKED, with the missing prerequisite |

## 5. Record it

```
dgh matrix set C0007 pass --baseline corpus/baseline/T014 --evidence reports/T014-compare --job 4411
dgh matrix set C0007 fail --defect CORE-731 --actual "Scanline truncated at 50 chars" --evidence reports/T014-verify
dgh matrix set C0007 blocked --actual "no saved 4.6 output; asked Larry for approved expected output"
```

The timestamp is added with your machine's timezone. Every `matrix set` also writes the journal, so the dashboard and stand-up pick it up without extra typing.

## 6. Check the matrix is consistent

```
dgh matrix check
dgh matrix coverage
```

`check` must print `0 problem(s)` before you sync or hand off.
