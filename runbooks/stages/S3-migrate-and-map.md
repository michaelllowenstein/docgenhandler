# S3 Migrate and map

**Exit evidence:** the template is migrated or compiled in the DEV Designer profile, its 23.4 version is recorded in the matrix, and any data-mapping change is captured in the mapping spec with a review.

## Steps

1. **Designer.** Open the template through the DEV Designer profile on the jumpbox (prdxprjmp04 is shared production infrastructure: keep to the DEV profile). Migrate or compile as the plan's `action` says (`migrate+compile`, `migrate`, `compile`). Record the new version:

   ```
   dgh matrix add --template <ID> --template-version <v> --workflow designer --scenario "compile/migrate" --environment DEV
   ```

   This is a shared-environment change. Before check-in, write down environment, template, expected effect and how you will verify it (normally S4 and S5 on the same template).

2. **Mapping.** When the 23.4 template expects a different data shape, describe it in the mapping spec rather than in the template:

   ```
   dgh map scaffold engagements/aaalife/samples/T001_policy.masked.xml --out engagements/aaalife/mapping/print_request.scaffold.csv --force
   ```

   Edit the CSV in Excel: `source,target,transform,required,notes`. Transforms chain with `|`: `trim`, `upper`, `digits`, `default:X`, `maxlen:50` (flag, never cut), `truncate:N`, `money:2`, `date:%m/%d/%Y>%Y-%m-%d`, `map:A=1;B=2`, `const:X`. Repeating groups carry `[]` on the repeating step in both columns, for example `/Print_Requests/Print_Request/Policy_Tables/Policy_Table[]/Plan_Code`.

3. **Prove the mapping on real shapes:**

   ```
   dgh map apply engagements/aaalife/mapping/print_request.scaffold.csv engagements/aaalife/samples/T001_policy.masked.xml --out reports/mapped.xml
   dgh map coverage engagements/aaalife/mapping/print_request.scaffold.csv engagements/aaalife/corpus/synthetic
   ```

   `apply` lists every issue (missing required source, maxlen breach, bad date, unmapped value). The identity scaffold round-trips the masked sample with zero differences, so any difference after your edits is the edit. `coverage` shows source fields missing across the corpus and leaves no rule maps.

4. **XSLT pieces** (pre-processing or analogue templates): lint and run them locally before they go near DEV.

   ```
   dgh xsl lint path/to/transform.xsl
   dgh engine compose path/to/templates engagements/aaalife/corpus/synthetic --out reports/compose
   ```

## Done when

The matrix row for the Designer step is PASS with the version, and the mapping spec change (if any) is committed with a note naming the Jira key.
