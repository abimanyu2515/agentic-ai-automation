"""Selenium runners, one per language (spec 0029).

Each runner writes the script and a platform owned harness into the test
case's run folder, checks the script with its language's safety rules, runs
it in a process that gets only the allowed environment, and returns the same
`PlaywrightRunResult` the Playwright runner does, so the queue, run files,
log analysis and bug reports need no change.
"""
