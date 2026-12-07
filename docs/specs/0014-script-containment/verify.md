# Verify: Script containment · spec 0014 · 2026-12-04

Setup: run `pnpm --dir backend/playwrightt install` and start the backend and the workspace.

## Commands
- [x] `pytest -q backend/tests/test_script_environment.py` passes. → AC-1
- [x] `pytest -q backend/tests/test_script_safety.py` passes. → AC-3, AC-4, AC-5
- [x] A real browser run through `PlaywrightRunner` on Windows passes, and a fake key set in the server's environment is not visible to the script. → AC-1
- [x] A real run through the workspace `POST /api/execute` passes, and the script's `process` holds only `env` with `TARGET_*` names. → AC-2
- [x] Dry run of the scanner over every stored script and the scripts of past runs. → AC-3
- [x] `pytest -q backend/tests/test_script_safety_enforcement.py` passes. → AC-5 to AC-9
- [x] A real batch through `BatchQueueManager`: a data driven script and an `orx` script pass, and a script with `require('fs')` ends as blocked. → AC-4, AC-6
- [x] The workspace `POST /api/execute` runs a data driven script, stops a property name built at run time, and answers 400 for `require('fs')`. → AC-4, AC-6
- [x] The accessibility and visual scan templates run through `PlaywrightRunner`. → AC-9
- [x] `pytest -q` is green and `pnpm --dir backend/playwrightt build` succeeds.

## UI / manual
- [x] Run one test case, one batch and one workspace run with a project that has credentials. → AC-1, AC-2, AC-6
- [x] Save a script that contains `require('fs')`. The save is refused with the line and the rule. → AC-8
- [x] Run a stored unsafe script. The run ends as `error` with the reason, with no retry, healing or bug. → AC-6
- [x] Run a standalone accessibility scan and a visual check. Both finish. → AC-9
