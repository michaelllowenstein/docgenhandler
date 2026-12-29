# docgenhandler 1.1.5 (15 December 2026)

Closes the four toolkit gaps listed in the Jira runbooks, and carries the short-`dgh` fix from the jumpbox thread.

| Ticket | Change | How to use it |
|---|---|---|
| CORE-670 | `pf verify` compares `.ps` files. It always checks the DSC header (%%Pages, fonts, setpagedevice). When Ghostscript is found (`[ps] gs`, else `gswin64c`, `gswin32c`, `gs` on PATH) it converts both sides to PDF and runs the normal PDF checks. New codes: VF011 DSC problem (warning), VF012 Ghostscript not found, bytes differ (warning). | `dgh pf verify <baseline> <candidate> -r <report>` with `.ps` files in both folders. `[ps] convert = false` turns conversion off. |
| CORE-671 | `[[pdf.regions]]` in preflight.toml: a named box on a page. VF013 (error) when the text block in the box moves more than `tolerance` points from the baseline, is missing, or spills over the edge. VF014 (warning) when no word-position reader is available (needs Poppler `pdftotext` or pypdf). New `dgh pf words PDF [--page N] [--box x0,y0,x1,y1]` prints word boxes so you can find the box. | Commented example in `engagements/aaalife/preflight.toml`. Coordinates are placeholders until Exela confirms the window. |
| CORE-707, CORE-710 | `ops logscan` signatures: `corrBatchJob` (info: shows the IBM i call happened), `xPressionSupport_auth` (HTTP 401/403 on the xPressionSupport SOAP path in http_access.log), `robocopy_fatal` (errorlevel 16), `PolicyXML_missing`, `JDOM_missing`. Reads NCSA access-log times. Scans `.log .txt .out .err`. Info-only hits (corrBatchJob, FFDC) no longer make the exit code 1. | `dgh ops logscan <log folder>` |
| CORE-714 | `runbooks/TIMINGS.md` section 5: column mapping for a 4.6 PROD job-history CSV (`--job-col`, `--start-col`, `--end-col`, `--doc-col`), time format, time zone and like-for-like rules. | Fill in the CONFIRM column when the export arrives. |
| (jumpbox) | Short `dgh` fix from the jumpbox thread, unchanged: `scripts/dgh-profile.ps1`, `scripts/profiles/jumpbox-PROFILE.ps1`, bare `dgh` prints help and a hint, `dghwhich`. | See `dgh-shortname-fix/README.md` for the jumpbox profile step. |

Tests: 145 run, OK (1 skipped), in a Linux container with Python 3.13, Ghostscript 10 and Poppler. Not run on the jumpbox or the CloudPC. The PostScript and region tests use hand-written synthetic files, not AAA Life output.
