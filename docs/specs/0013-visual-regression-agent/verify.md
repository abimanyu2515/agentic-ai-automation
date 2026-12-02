# Verify: Visual Regression Agent · spec 0013 · 2026-11-30
_Steps derived from spec 0013 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

Setup:
- Run `alembic upgrade head`, then `pnpm --dir backend/playwrightt install` and `pnpm --dir backend/playwrightt build`, then start the backend.
- Use a project with a target URL and at least one scripted test case. Turn on **Visual regression** in project settings.

## UI / manual
- [x] Run a test case. The execution details show a Visual Regression section where every visited page is `NEW` and the gate is PASS. → AC-1, AC-3, AC-10
- [x] Run it again with no changes. Every page is `UNCHANGED`. → AC-4
- [x] Change the target page (for example a CSS colour) and run again. The page is `CHANGED`, with a change %, a diff image, and an AI verdict and summary. The gate is WARN. → AC-4, AC-5, AC-7
- [x] Open the review panel. The side by side, diff, and slider views all show images. → AC-10
- [x] Approve the page. The gate becomes PASS, and the next run shows `UNCHANGED`. → AC-3, AC-6, AC-7
- [x] Set the gate mode to block and reject a change. The gate is BLOCKED, and the functional result is unchanged. → AC-6, AC-7
- [x] Add a mask selector for a dynamic element (such as a clock). That element is blacked out in the screenshot, and changes to it are ignored. → AC-1
- [x] On the project dashboard, use Run visual check. The page checklist is shown, and the check moves from queued to running to succeeded. → AC-9
- [x] In the baselines list, revert a page. The previous version becomes active. → AC-3
- [x] Download the HTML and PDF reports. Both have a Visual Regression section. → AC-11

## Commands
- [ ] `pytest -q backend/tests/test_visual_diff.py backend/tests/test_visual_regression.py backend/tests/test_visual_triage.py backend/tests/test_visual_scans.py` all pass. → AC-2 to AC-9, AC-12, AC-13
- [x] `GET .../visual/gate` with both ids or neither returns 422. A batch with one blocked run returns BLOCKED. → AC-8
- [x] `GET .../visual/reports/<rid>/images/current/..%2Fx.png` returns 404. → AC-13
- [ ] `pytest -q` is green, and `pnpm --dir backend/playwrightt build` succeeds.
