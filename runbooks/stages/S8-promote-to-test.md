# S8 Promote to TEST

**Exit evidence:** the signed-off template version is in TEST and one interactive and/or batch smoke case passes there, recorded in a TEST matrix row.

TEST details (servers, VIPs, context roots, repository database, PFISH paths, log location, Designer profile, delivery controls) need a separate confirmed reference. Until it exists, S8 is BLOCKED for every template: say so in the stand-up (gate CORE-712).

## Steps

1. Add the TEST reference to a new workspace or a `[vars]` block of a `test.toml` audit config, never mixed with DEV values.
2. Run the TEST environment audit ([E1](E1-environment-audit.md)) with that config.
3. Promote the batch of signed-off templates through the agreed mechanism (owner: release/OpenText admin). Record which versions moved.
4. Smoke one case per workflow:

   ```
   dgh matrix add --template <ID> --environment TEST --workflow interactive --template-version <v> --baseline-reference corpus/baseline/<ID>
   ```

   then render, compare and `matrix set` exactly as in DEV.

## Done when

TEST rows exist and pass for the promoted batch, and gate CORE-714 (TEST performance and exit) can start.
