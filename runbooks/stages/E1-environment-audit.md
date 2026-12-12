# E1 Environment audit

**Exit evidence:** a dated `dgh audit run` report for DEV, diffed against the previous run, with every failing check either explained or mapped to a Jira item.

The audit is read-only: DNS, TCP, HTTPS and certificates, Liberty and JDK versions, share paths and recent files, log freshness and error signatures, and a read-only SQL query when credentials are exported. Checks marked CONFIRM in `engagements/aaalife/audit/dev.toml` are warnings until the owner confirms the value.

## Steps (WSL on VPN, or the jumpbox)

1. Mount the shares read-only as described at the top of `dev.toml` (for example `sudo mount -t drvfs '\\devpfish02\data' /mnt/pfish`).
2. Export the read-only SQL login for this shell only (from the vault, never into a file):

   ```
   WSL$  export DGP_SQL_USER=... DGP_SQL_PASSWORD=...
   ```

3. Plan and run:

   ```
   dgh audit plan engagements/aaalife/audit/dev.toml
   dgh audit run  engagements/aaalife/audit/dev.toml --out reports/audit/dev-$(date +%Y%m%d-%H%M)
   ```

   One check only (for example the VIP question in CORE-746): `--only CORE-746`.

4. Compare with the last run:

   ```
   dgh audit diff reports/audit/dev-20261211-0900 reports/audit/dev-20261214-0900
   ```

   `improved`, `regressed` and `new` lines are what changed in the environment since then.

5. Each failing check names its Jira key. Add the report path to that issue as evidence.

## Practice without the environment

```
dgh audit demo
```

Runs the audit against a local fake environment, simulates a fix and shows the diff (`app-logs` and `share-archive` go from fail to pass).
