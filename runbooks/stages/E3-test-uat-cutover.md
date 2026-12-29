# E3 TEST, UAT and cutover gates

**Exit evidence:** the Jira gates close in order, each with the evidence named below. `dgh jira summary` and `dgh dash` show the order, owner and what blocks each gate.

| # | Gate | Evidence to close it |
|---|---|---|
| 1 | CORE-588 Close DEV validation | DEV audit clean or explained (E1); interactive and batch smoke PASS; blockers CORE-702, 706, 707, 708 closed |
| 2 | CORE-709 Rehearse repository restore and schema upgrade in DEV | restore run log, row counts before/after, timing; owner currently unassigned |
| 3 | CORE-712 Build TEST and prove promotion readiness | TEST reference confirmed; TEST audit report; one promoted template smoke PASS |
| 4 | CORE-713 Validate authoring clients | Designer/xWord/xDesign open, edit, save, check-in on the agreed workstation; blocked by CORE-710 |
| 5 | CORE-714 TEST performance and exit | batch volume run timings vs 4.6; matrix coverage at target in TEST |
| 6 | CORE-715 UAT (four business days) and go/no-go | UAT cases and sign-offs; open defects with severity and decision |
| 7 | CORE-717 Production cutover with rollback | cutover plan, rollback trigger and steps, owner per step, comms |
| 8 | CORE-716 Handover to Operations | runbooks, monitoring, known issues, support contacts |

## Working back from 31 December

`dgh migrate plan` holds back three business days (`--reserve 3`) before the deadline for TEST, UAT and cutover. With 14 business days left on 12 December that leaves 11 working days for DEV template work. UAT alone is four business days, so the reserve is already tight: raise it in the stand-up if template work slips into the reserve.

```
dgh migrate plan --reserve 3
dgh migrate plan --reserve 5      # what the template pace must be if UAT needs a buffer day
```

## Go/no-go checklist (CORE-715)

1. `dgh matrix coverage` in TEST: templates passing vs target, list of BLOCKED with owners.
2. Open client defects by severity (`dgh dash`), each with a decision: fix before go-live, workaround, or accepted.
3. Latest TEST audit report clean or explained.
4. Rollback rehearsed (CORE-717) with the restore timing from CORE-709.
5. Named owner for each cutover step and for the first business day after.

Cutover and production changes are never run from this toolkit. It produces the evidence; the change owner executes.
