# S1 Baseline

**Exit evidence:** for each template in scope, a saved 4.6 SP1 output (or a reviewer-approved expected output) is on file under `corpus/baseline/<template>/`, and its reference is in the matrix row.

The 4.6 DEV host (devxpression01) is being retired, so saved outputs are the only baseline. Losing one means asking a reviewer to approve an expected output instead.

## Steps

1. **Scope.** Generate the plan from the repository document list and agree the list with the team. The plan separates production documents from backups, tests and variants and says which rule decided each one.

   ```
   dgh migrate plan --doclist engagements/aaalife/samples/likely_active_docs.csv
   dgh inventory import engagements/aaalife/samples/likely_active_docs.csv --out reports/inventory
   ```

   Review `reports/migration/migration_path.csv`. Rows with action `confirm-scope` need a person to say in or out. `retire-candidate` rows are copies to exclude only after confirmation. Set `target_templates` in `workspace.toml` to the agreed count (currently 100, marked CONFIRM).

2. **Collect saved outputs.** For each in-scope template, copy the saved 4.6 output (PDF plus any XML/index/job summary) into `corpus/baseline/<template>/` on the jumpbox. Keep the source location and date in a `SOURCE.txt` beside it.

3. **Seal them.**

   ```
   dgh pf manifest create engagements/aaalife/corpus/baseline reports/baseline-manifest.json
   ```

   Re-check before every compare run (`dgh pf manifest check engagements/aaalife/corpus/baseline reports/baseline-manifest.json`). A changed baseline invalidates every PASS that used it.

4. **No baseline?** Add the matrix row and set it BLOCKED with the reason, then ask the designated reviewer to approve an expected output. Record who approved it in `baseline_reference`, for example `approved-expected/T031.pdf (approved by F. Carillo 2026-12-15)`.

## Done when

`dgh matrix coverage` shows every in-scope template with at least one row, and no row is PENDING for lack of a baseline without being marked BLOCKED.
