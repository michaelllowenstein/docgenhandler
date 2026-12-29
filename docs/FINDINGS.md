# Findings from building the toolkit (12 December 2026)

These came out of running the tools on the materials in project files. None of them come from access to the DEV servers. Each says whether it is confirmed (observed in the files) or inferred.

1. **The real Print_Request sample has a 63-character Scanline. The configured limit is 50.** Confirmed in `policy.xml` (`Calculated/Scanline`). `dgh pf validate` reports it as XP014 on the masked sample and on every synthetic document made from it. The 50 is marked CONFIRM in `preflight.toml`. Inferred link: CORE-764 (strings longer than the schema length cause a SQL truncation error) and the Policy Print cluster CORE-730/731/770. Next check: the real column or field length in the 23.4 print profile and SQL table, compared with 63.

2. **The older `print_request.xsd` rejects the real export.** Confirmed: validating `policy.xml` against it fails with "Element 'Header': This element is not expected". So any earlier gate that passed against that XSD only ever checked synthetic data shaped to it. The workspace now uses `schemas/print_request.inferred.xsd`, inferred from the masked sample. It describes one sample, not the contract. Review it with whoever owns the extract before gating on it.

3. **The 100-template migration story CORE-593 is unassigned.** Confirmed in both Jira exports. So are CORE-709 (repository restore rehearsal), CORE-714, CORE-715, CORE-716 and CORE-717, four of the eight promotion gates.

4. **Two items are overdue as of 12 December:** CORE-702 (meeting with OpenText about batch issues, 10 days) and CORE-740 (dedicated OpenText support, 5 days). Confirmed from the due dates in the exports.

5. **The Policy Print defects look like one investigation, not four.** CORE-730, CORE-731, CORE-764 and CORE-770 share a parent (CORE-721) and the symptom area (Policy Print batch, data exception, SQL truncation). Inferred. One first-divergence analysis (fixture, then mapping, then SQL column) should cover them.

6. **CORE-680 (port the letter-comparison script to TypeScript) overlaps `dgh compare` / `dgh pf verify`.** Inferred. Worth deciding whether the port is still needed.

7. **Pace.** With 14 business days left and 3 held back for TEST, UAT and cutover, `dgh migrate plan` on `likely_active_docs.csv` puts 32 families in scope at 2.91 a day, and flags 81 families as `confirm-scope` and 177 backup or test copies as retire candidates. Against the stated 100 templates the dashboard needs 7.1 a day. The in-scope count needs agreeing first, because it changes the required pace by more than a factor of two.
