"""Read-only environment audit: config-driven checks, evidence reports, Jira mapping.

Modules:
  config.py  load and validate the audit TOML, substitute ${vars}
  checks.py  one function per check type; each returns a Result and never writes to the target
  runner.py  ordering, dependencies, timeouts, parallelism
  report.py  report.json / report.md / report.html / jira/<KEY>.txt and the diff of two runs
"""
