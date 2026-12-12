# 06 Refresh test data

**Goal:** turn a new real sample into masked and synthetic fixtures that are safe to carry off the jumpbox, and keep the rehearsal data out of the client evidence.

## 1. Mask on the jumpbox (real data never leaves it)

Put the real file in `engagements/aaalife/samples/raw/` (git-ignored, excluded from sync).

```
PS>  .\dgh.ps1 pf mask engagements\aaalife\samples\raw\T002_policy.xml -o engagements\aaalife\samples\T002_policy.masked.xml
```

Masking is deterministic for a given `DGH_MASK_SALT`: the same policy number masks to the same value in every file, so joins across files still work. Rules live in `preflight.toml` `[[mask]]`: names, addresses, policy/member/client numbers, phones, DOB, Scanline, GUIDs, Zip and CSZ (company addresses are kept). Open the masked file and search for one real name and one real policy number before you move it anywhere. If a new element holds personal data, add a `[[mask]]` rule and mask again.

## 2. Check the shape against the schema

```
dgh pf validate engagements/aaalife/samples/T002_policy.masked.xml
dgh pf profile-diff engagements/aaalife/samples/T001_policy.masked.xml engagements/aaalife/samples/T002_policy.masked.xml
```

If the new sample has elements the inferred XSD does not know, regenerate it from all masked samples and review the diff:

```
dgh pf infer-xsd engagements/aaalife/samples/*.masked.xml -o engagements/aaalife/schemas/print_request.inferred.xsd
git diff engagements/aaalife/schemas/
```

The inferred XSD describes the samples, not the contract. The older `schemas/print_request.xsd` rejects the real export (`Header` not expected), so do not gate on it until it is reconciled with the real shape.

## 3. Generate a synthetic corpus

```
dgh data synth engagements/aaalife/samples/T001_policy.masked.xml --out engagements/aaalife/corpus/synthetic --count 100 --seed 1
dgh data scenarios engagements/aaalife/samples/T001_policy.masked.xml --xpath //Policy_Tables/Policy_Table --out engagements/aaalife/corpus/scenarios --counts 0,1,3
```

`synth` keeps the structure and value shapes, varies names, numbers, dates, money and repeat counts, and writes a manifest. `scenarios` makes the zero / one / many variants of a repeating section.

## 4. Rehearsal defects (training and tool checks only)

```
dgh data inject engagements/aaalife/corpus/synthetic --out engagements/aaalife/corpus/rehearsal --count 10 --seed 7
```

The register (`rehearsal.rehearsal_defects.csv`) and answers file are written beside the corpus, never into `tracker/`. These rows are marked `found_in=rehearsal`; `dgh matrix check` and the dashboard exclude them from client counts.

## 5. Record it

```
dgh log --kind run "Masked T002 sample; regenerated inferred XSD (2 new optional elements); synthetic corpus 100 docs seed 1"
```
