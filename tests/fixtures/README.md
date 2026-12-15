# Test fixtures

`aaalife/` is a frozen copy of `engagements/aaalife/` as shipped in 1.1.4 (journal excluded). The
tests read this copy, never the live engagement folder, so editing your workspace (deadline, mask
rules, preflight fields, gates) cannot make the test suite fail. Only the synthetic/masked sample
is included; nothing here is client data.
