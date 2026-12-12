# S7 Sign-off

**Exit evidence:** the template's rows are all PASS or APPROVED_DIFFERENCE, `dgh matrix check` is clean, and the reviewer's sign-off is recorded.

## Steps

1. Show the reviewer the template's rows and evidence:

   ```
   dgh matrix list --template <ID>
   dgh matrix check
   ```

2. Record sign-off in `tracker/inventory.csv` (`signoff` column: name and date) and log it:

   ```
   dgh log --kind decision "<ID> signed off by <reviewer>" --ref CORE-593
   ```

3. Update Jira (CORE-593 subtasks or the template story).

## Status reporting

`dgh matrix coverage` gives templates PASS / FAIL / BLOCKED / PENDING against `target_templates`. Report coverage by template and by source case, and keep synthetic and rehearsal results out of the client numbers (the tools already exclude them).

## Done when

The template counts as passing on `dgh dash`.
