# S2 Pre-flight

**Exit evidence:** every fixture used for a template passes `dgh pf validate` against `preflight.toml` and the reviewed XSD, or its failures are logged as data defects.

## What pre-flight checks (codes from xpkit)

| Layer | Codes |
|---|---|
| Bytes and parser: BOM, declared vs actual encoding, control characters, DOCTYPE, size, depth | XP001 to XP008 |
| JDK 21 parser limits the 23.4 server enforces (entity expansion, attribute and name limits, maxOccurs) | XP009 |
| XSD validation | XP010 |
| Required paths, types, max lengths (for example Letter_Code, Scanline), enums, duplicate keys | XP011 to XP016 |
| Business rules (XPath assertions, for example insured present, policy number consistent) | XP020 |
| Characters not printable in the output code page | XP021 |

`dgh pf explain CODE` prints what a code means and the usual fix.

## Steps

1. Validate the fixtures for the wave:

   ```
   dgh pf validate engagements/aaalife/corpus/candidate-inputs -r reports/wave1-preflight
   ```

   Reports: JSON, JUnit XML and HTML in `reports/wave1-preflight/`.

2. Split big batch files to one record per file if you need per-record evidence:

   ```
   dgh pf split big_extract.xml -o reports/split
   ```

3. Repair fixture-only problems (encoding, BOM, stray control characters) with `dgh pf normalize` and keep the original. Do not "repair" real data to make a template pass: a real-data problem is a finding.

4. Known real finding: the masked AAA Life sample's `Calculated/Scanline` is 63 characters against the configured 50-character limit (XP014). That limit is marked CONFIRM in `preflight.toml` and is linked by inference to CORE-731. Confirm the real limit with the print vendor or Larry before treating it as either a data defect or a config error.

## Done when

The wave's fixtures exit `0`, or each failing fixture has a defect or a BLOCKED row explaining it.
