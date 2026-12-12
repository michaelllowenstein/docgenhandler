# S6 Triage, fix, retest

**Exit evidence:** each difference from S5 is one of: a client defect with a fix and a passing retest, an approved difference with the approver named, or still open with an owner and a next check.

## Steps

1. Group differences by cause before fixing anything:

   ```
   dgh jira summary
   dgh dash
   ```

   A shared component, mapping rule or server setting can explain many templates. Fix it once.

2. For each cause, log it ([03 Log a defect](../daily/03-log-defect.md)), naming the first divergent layer.

3. Propose the smallest fix in the layer that broke: mapping spec, preflight rule, template logic, shared asset, or server setting. Keep the original artifact. Show the diff in the defect. A server or shared-template change needs the environment, object, expected effect and verification step written down first.

4. Retest:
   - the original failing case,
   - a nearby passing control (a template that shares the component but passed),
   - the zero / one / many variants if a repeat was involved (`dgh data scenarios`),
   - every other case linked to the defect.

   ```
   dgh compare corpus/baseline corpus/candidate --out reports/CORE-731-retest
   dgh matrix set C0007 pass --baseline corpus/baseline/T014 --evidence reports/CORE-731-retest
   ```

5. Approved differences: only a reviewer can approve one. Record it:

   ```
   dgh matrix set C0009 approved_difference --actual "Footer date format DD-MMM-YYYY in 23.4; approved by F. Carillo 2026-12-16" --evidence reports/wave1-compare
   ```

## Done when

No FAIL row without a defect ID, and every defect is either closed with a retest reference or has an owner and a dated next check.
