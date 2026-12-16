# docgenhandler 1.1.7 (16 December 2026)

1.1.7 = 1.1.6 plus an end-to-end check of every command, the fixes it found, and a mock data set.

## How it was checked

`tools/smoke-all.py` runs all 80 command steps (every subcommand of `dgh`, some twice) with valid arguments against `tools/make-mock.py` data, in a scratch copy of the workspace. Three machines were simulated:

| Machine shape | Before 1.1.7 | 1.1.7 |
|---|---|---|
| Full (lxml, pypdf, Poppler, Ghostscript) | 75 of 80 ok (4 were wrong arguments in the first harness draft, 1 real bug: `gate`) | 80 of 80 |
| Bare (lxml only: no pypdf, Poppler or Ghostscript), like a fresh jumpbox venv | `compare` on PDFs exit 2 with `FileNotFoundError: 'pdfinfo'`; `selftest` failed 2 tests | 78 ok + 2 skipped with "pip install pypdf, or add Poppler to PATH" |
| Bare + pypdf | `compare` on PDFs exit 2 (`pdfinfo` missing) | 80 of 80 |

## Fixes

| Command | Before | After |
|---|---|---|
| `compare` on PDFs without Poppler | every PDF row an error, exit 2, cause only inside parity.json | reads pages and text with pypdf (warning on the row); fonts and raster skipped when their Poppler tool is missing. Without pypdf too: one clear message naming both installs. Every compare error is now also printed to the screen |
| `gate` (rehearsal) | always "worst exit code: 2" because the rehearsal injects unparseable XML on purpose | that is a finding (1) in rehearsal mode; still 2 with `--real` |
| `selftest` without a PDF word reader | 2 failures in the 1.1.5 region tests | those tests skip, as the other PDF tests already did |
| `ops reconcile` with no folders | printed `{}` and exit 0 (looked like a pass) | error: needs `--input`, `--archive` or `--output` |
| `sync verify/plan/apply` without a zip | `TypeError: ... not 'NoneType'` | "sync apply needs the bundle: dgh sync apply <zip> [dest]" |
| `pf words` on a PostScript file | `PdfReadError: startxref not found` | "not a PDF", with the Ghostscript command to convert it |
| `xml validate FOLDER` | `OSError: ... Is a directory` | validates every `*.xml` in the folder |
| `data synth FOLDER` | `OSError: ... Is a directory` | "takes ONE sample XML file" |
| `normalize` with XML input | "Expected .json or .csv" | names the file and points to `dgh pf normalize`; help text for both arguments |
| `doctor` | no pypdf or Ghostscript line | shows pypdf, `gs` and `gswin64c` |

## Added

- `tools/make-mock.py` (`dgh tools run make-mock DIR`): 58 synthetic files. The 12 Print_Request records are built on the masked T001 sample's structure, so all 12 pass the engagement pre-flight; three broken ones fail for known reasons (XP001 malformed, XP014 63-digit scanline, an over-length address for CORE-764). Corpus T001 to T003 in XML, PDF, PostScript and text with known differences; Liberty, access, job and Post_Batch logs carrying every logscan signature; a PROD 4.6-shaped job-history CSV; PFISH folders in every reconcile state; a Jira export.
- `tools/smoke-all.py` (`dgh tools run smoke-all MOCK OUT`): the 80-step check, with `OUT/smoke.csv` and one log per step.
- `runbooks/COMMANDS-MOCK.md`: every step's exact command and expected exit code, with zsh and PowerShell setup.
- `tests/test_usability.py`: 10 tests for the fixes and the mock data.

Tests: 155 run, OK (1 skipped) with all optional tools; 155 run, OK (10 skipped) with lxml only. Not run on Windows, the jumpbox or the CloudPC.
