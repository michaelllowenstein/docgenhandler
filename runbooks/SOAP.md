# dgh soap: web-service contract drift (4.6 to 23.4)

## Why this exists

Callers written against the xPression 4.6 web services can fail against 23.4. That includes Pilotfish direct calls, the FAST interfaces and the vendor process that splits applications and loads them. On the 21 Dec call, OpenText (Brandi) confirmed that the web services and WSDLs changed in the 20.x line and that the change is in the release notes. A request in the 4.6 shape then fails at the SOAP layer before any template runs. The application never reaches xPression or Content Navigator (CORE-820).

`dgh soap` does not guess OpenText's element names. It reads the WSDLs you give it.

| Step | Command | Output |
|---|---|---|
| 1. Contract | `dgh soap contract NEW.wsdl --out c23.json` | operations, request shapes, endpoints |
| 2. Impact | `dgh soap diff OLD.wsdl c23.json --map map.json` | every breaking change, plus a **draft** map |
| 3. Callers | `dgh soap callers FAST_REPO PF_CONFIG --contract c46.json --out callers.csv` | who still calls the old shape |
| 4. Evidence | `dgh soap logscan LOGS --since YYYY-MM-DD --map hints.json --extract EVID\envelopes` | faults clustered by cause, map hints from the server's own messages, logged requests saved as files |
| 5. Classify | `dgh soap check REQUESTS --contract c23.json --out check.csv` | PASS, WARN or FAIL per file, with the reason |
| 6. Repair | `dgh soap fix REQUESTS --map map.reviewed.json --contract c23.json --out NEWDIR` | repaired copies, masked diffs, `fix-manifest.csv`, a re-check |

Exit codes: 0 means clean, 1 means findings, 2 means a usage or input error.

## Rules

- `fix` writes only under `--out`, which must be a new folder outside the source. Originals are never changed.
- A required element that is new in 23.4 is added only if map.json gives a value. `diff` writes `"value": null` and `fix` skips nulls, so a file stays `STILL FAILING: MISSING_REQUIRED` until a person sets an approved value.
- Reports print element names, files and line numbers, never values. `.diff` files mask text content unless you pass `--raw-diff`.
- Extracted envelopes and repaired files hold real application data. Keep them under `C:\work\evidence\...`. Don't put them in xpush, `dgh sync pack` or ticket attachments.
- Replaying a repaired request into TEST or PROD is a submission. It needs the environment, the object, the expected effect and a verification step, plus approval from Larry or Melissa. dgh never sends anything.

## Getting the WSDLs

- 23.4: request `?wsdl` from the deployed service on a TEST node, then save every `?xsd=` import beside it under the name after `=`. `contract` warns about any import it can't resolve, and `diff` refuses to run until they are all saved.
- 4.6: the 4.6 host is retired. Look for saved copies in the FAST repo, the Pilotfish configuration or the caller projects: `dgh soap callers <repo> --term wsdl --term xFramework`. If no copy exists, the logscan hints and the check findings against the 23.4 contract still identify the breaking differences.

## What check reports

| Code | Meaning |
|---|---|
| PARSE | the file isn't well-formed XML |
| NOT_SOAP | the root isn't a SOAP Envelope |
| SOAP_VERSION | a SOAP 1.1 envelope against a 1.2 binding, or the reverse |
| UNKNOWN_OPERATION | no operation with this name (the closest name is suggested) |
| NAMESPACE | the right local name in the wrong namespace (the classic 4.6 to 20.x break) |
| UNEXPECTED_ELEMENT | an element that isn't in the contract (the closest name is suggested) |
| MISSING_REQUIRED | the contract requires an element that's absent |
| ORDER | an element is out of sequence order. JAXB often rejects this. |
| TOO_MANY | an element occurs more than its maxOccurs allows |
| SOAPACTION | the HTTP dump's SOAPAction header doesn't match the contract |

## What logscan clusters

Logscan reads CXF and JAX-WS messages (Unexpected wrapper element, unexpected element ... Expected elements are, Cannot find dispatch method, Message part ... was not recognized), JAXB unmarshal errors, SOAP faults, SOAP version and Content-Type errors, Liberty SRVE0190E for old endpoint paths, HTTP 5xx, security errors (401, WSS, CWWKS) and missing JAX-WS, CXF or JDOM classes. It understands both xBatch timestamps and Liberty's `[12/21/26, 10:15:02:120 EST]` format.
