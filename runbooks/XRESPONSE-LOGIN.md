# Defect: some users can't log in to xResponse on DEV and TEST

**Status:** OPEN, being diagnosed. Nothing below has been confirmed against logs or the database yet.
**Owner:** Michael (diagnosis); fix owner depends on the cause (xPression config owner, DBA, or AD group owner).
**Opened:** 2026-12-14.

## Impact
Some team members can't use xResponse on DEV or TEST, which blocks interactive document checks for those users. Other users can log in.

## Reproduction
1. Open the xResponse login page on DEV (`https://devxpression03.aaalife.com:9443/xResponse`, context root unconfirmed) or on TEST.
2. A failing user enters their user ID and password and clicks **Login**.

**Expected:** the xResponse home page.
**Actual:** the login page again, with "Your xResponse session has timed out." (screenshot 2026-12-14 12:50 CST; user ID masked).

## Evidence so far
- **Confirmed:** the failure is the timeout message on the login page; it affects some users only, on both DEV and TEST.
- **Confirmed (Michael):** xResponse permissions live in the database and are loaded from config files.
- **Observed:** Michael's own AD groups include `xDashboard Users-t1`, `xDevKit Users-t1` and `xPresso for Word User`; no group with xResponse in its name.
- **Observed:** the login screenshot shows an upper-case user ID; the Windows profile for the same ID format is lower-case.

## Hypotheses (ranked)
1. **Missing xResponse user or permission rows** for the failing users in the 23.4 database. They weren't carried over from 4.6, or aren't in the config file that loads them. The app authenticates, finds no row, drops the session and shows the timeout message.
2. **User ID case or format mismatch:** `P9…` vs `p9…`, or `AAALIFE\id` vs `id`, with a case-sensitive collation (`_CS_` or `_BIN`).
3. **Rows exist, but the permission values differ** from a working user's.
4. **Session cookie problem:** another xPression app's `JSESSIONID` on the same host, a VIP without sticky sessions, or a browser cookie policy.
5. **AD group mapping.** Less likely now that permissions are known to be in the database.

## Discriminating checks (read-only)
| # | Check | Where | Points to |
|---|---|---|---|
| 1 | The failing user logs in from an **InPrivate** window, using the server host name, with no other xPression tabs open | browser | succeeds: H4 |
| 2 | A working user enters a **wrong** password: is the message different? | browser | if different, failing users' passwords are accepted: H1–H3 |
| 3 | `xsql "SELECT DATABASEPROPERTYEX(DB_NAME(),'Collation') AS c" -Database <db>` | jumpbox | `_CS_`/`_BIN` makes H2 possible |
| 4 | Find user/permission tables: `INFORMATION_SCHEMA.COLUMNS` where the table name is like USER/ROLE/PERM/RESP | jumpbox `xsql` | — |
| 5 | `SELECT * FROM <table> WHERE UPPER(<usercol>) IN ('GOODUSER','BADUSER')` | jumpbox `xsql` | no row: H1; differing case: H2; differing values: H3 |
| 6 | `Select-String -Path '<xResponse config folder>\*' -Pattern 'GOODUSER' -List` | jumpbox | which config file defines users |
| 7 | Liberty `messages.log`: `CWWKS1100A` (authentication), `CWWKS9104A` (authorization), `CWIML4537E` (user not found) | server team | H5 or an account problem |

## Proposed fix (after the cause is confirmed)
- **H1/H3:** add or correct the users in the xResponse **config file**, then load it the normal way (import or startup). Don't fix it with a direct database `UPDATE`, because the next load overwrites it.
- **H2:** normalise the IDs in the config file to the form the app looks up; record the rule for TEST/PROD.
- **H4:** a browser or session guidance note, or a load-balancer stickiness request.
- **H5:** an access request to the group owner.

This is a shared DEV change, so give notice of the file, the users and the time before making it.

## Retest scope
- One failing user and one working user (the control), on DEV, then TEST.
- A user whose ID was entered in upper case and one in lower case, if H2.
- Record the cause and the config entry, so TEST and PROD provisioning use the same rule.

## Open questions
- Which config file holds xResponse permissions, and how does it get into the database?
- What is the xPression database name on `devsql28`? (`xsql "SELECT name FROM sys.databases"`)
- Did the failing users have xResponse access on 4.6?
