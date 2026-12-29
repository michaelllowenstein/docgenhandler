# docgenhandler 1.1.9 (21 December 2026)

1.1.9 is 1.1.8 plus `dgh soap`, which detects and repairs web-service contract drift between xPression 4.6 and 23.4. OpenText confirmed on 21 Dec that the 20.x web services and WSDLs changed. Callers still sending the 4.6 request shape fail before any template runs (CORE-820). See [runbooks/SOAP.md](runbooks/SOAP.md).

## Added

- `docgenhandler/soap.py` with `dgh soap contract | diff | check | logscan | fix | callers`.
  - `contract`: WSDL 1.1 plus local or saved `?xsd=` imports, turned into a contract JSON. It records operations, request element shapes (sequence, all, choice, extension, ref, min and max occurs, element form), the SOAP version, the soapAction and the endpoints.
  - `diff`: old versus new contract. It reports namespace, operation, wrapper and element renames (marked for review), removals, required additions, newly required elements, cardinality, type, order, SOAPAction and endpoint changes. It writes a DRAFT map.json.
  - `check`: request files, which can be plain XML, raw HTTP dumps with headers, MTOM, or envelopes embedded in other text. It checks them against a contract recursively and reports PASS, WARN or FAIL with coded findings. Without a contract it checks the envelope and prints a census.
  - `logscan`: SOAP, CXF, JAX-WS and JAXB faults, endpoint 404 and 5xx errors, security errors and classpath errors, clustered by cause. It derives map hints from "expected X, found Y" messages, and `--extract` saves logged envelopes as files along with the fault that followed each one.
  - `fix`: applies a reviewed map (namespaces, operations, renames, drops, valued additions, the SOAP 1.1/1.2 envelope, contract order) and keeps prefixes and values. It writes new files, masked diffs, `fix-manifest.csv` (SHA-256 in and out, the changes, and the result before and after) and `map-used.json`. It refuses to write into the source folder, and it never writes a null value.
  - `callers`: finds endpoint URLs, contract namespaces, operation names, soapActions and endpoint paths in code and config, skipping the standard SOAP and W3C namespaces.
- `tests/test_soap.py`: 12 tests on synthetic WSDLs, requests and a log in `tests/fixtures/soap` (example.invalid namespaces, which are not OpenText's).
- `runbooks/SOAP.md`.

Tests: 183 run, OK (2 skipped) on Linux with lxml. Not run on Windows, the jumpbox or the CloudPC, and not run against the real 23.4 WSDL, which hasn't been captured yet.
