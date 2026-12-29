# 03 Log a defect

**Goal:** a ticket-ready record that names the first divergent layer, so a shared cause is fixed once.

## 1. Look for an existing cluster first

```
dgh jira summary
dgh dash
```

The "Defect clusters by parent" lines group open Jira defects. If your case matches one (for example the Policy Print cluster CORE-730, CORE-731, CORE-764, CORE-770), add your case to that defect instead of opening a new one.

## 2. Find the first divergent layer

Work down the list and stop at the first layer that differs:

1. XML parse and encoding: `dgh pf validate FILE` (XP001 to XP008)
2. Schema and required fields: XP010 to XP016
3. Data binding and mapping: `dgh map apply mapping/print_request.scaffold.csv FILE --out m.xml`, then `dgh pf diff FILE m.xml`
4. Conditional logic and repeats: compare the zero / one / many variants (`dgh data scenarios`)
5. Shared assets: does the same difference appear on other templates using the same component?
6. Render: `dgh pf verify` page count, fonts, page breaks (VF004 to VF008)
7. Archive and delivery: [05 Batch intake](05-batch-intake-and-logs.md)

## 3. Write the record

Add a row to `engagements/aaalife/tracker/defects.csv` (client defects only):

```
id,templates,root_cause,severity,status,found_in,observed,expected,remediation,evidence,fix_ref,opened,closed
D007,T014;T015,field_length,high,open,DEV,Scanline cut at 50 chars,Full 63-char scanline as in 4.6 output,Widen field in print profile (owner: Larry),reports/T014-verify,CORE-731,2026-12-14,
```

Then check it:

```
dgh defects check engagements/aaalife/tracker
```

For Jira, use the template in `03-defect-log.md` (project files): impact, reproduction (environment, template and version, source, fixture, workflow, timestamp with timezone, job ID), expected and baseline, actual and evidence, first divergent layer, cause marked confirmed/inferred/unknown, smallest fix and rollback, retest scope, owner.

## 4. Link it

```
dgh matrix set C0007 fail --defect CORE-731 --evidence reports/T014-verify --actual "Scanline cut at 50"
dgh log --kind defect "T014 Scanline truncation, same cause as CORE-731" --ref CORE-731
```

## Rules

- One defect per shared cause; list every affected case.
- A rehearsal or synthetic case never goes into `defects.csv` or Jira. `dgh matrix check` rejects rows whose source is `rehearsal`.
- If you cannot reproduce it, it is BLOCKED with the missing information, not a defect.
