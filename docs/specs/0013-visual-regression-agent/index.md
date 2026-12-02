# 0013. Visual Regression Agent: screenshot baselines, pixel diffs, AI triage, review, and a release gate

**Date**: 2026-11-30
**Status**: In Progress

## Summary

This spec adds a Visual Regression Agent, the Phase 3 follow up of spec 0011. It checks whether the project's pages still look the way a person last approved.

- **Capture.** After each test run, the agent takes a full page screenshot of every page the test visited. It reuses the URL recorder from the accessibility scan session. A standalone "Run visual check" dialog captures chosen pages on demand.
- **Compare.** A deterministic pixel diff compares each screenshot with the page's approved baseline. The first capture of a page becomes its baseline.
- **Triage.** A vision LLM looks only at changed pages. It labels each change as a likely bug, an intended change, or noise, and describes it in plain words.
- **Review.** A person approves a change, which makes the new screenshot the baseline, or rejects it.
- **Gate.** A release gate (pass, warn, or blocked) that CI can read is computed from unapproved changes. The AI verdict never changes the gate.

Phase 1 uses one desktop viewport (1280×800) and creates no bug drafts.

## Requirements

**User stories**:
- As a tester, I want every test run to catch visual changes on the pages it visits, so layout and style regressions are found without extra test scripts.
- As a reviewer, I want to see the baseline, the new screenshot, and the highlighted difference side by side, and approve or reject each change.
- As a QA lead, I want a gate CI can read that warns or blocks while changes are unreviewed, and passes once a person has approved them.
- As a tester, I want to capture chosen pages on demand, including pages behind login, without writing a test case.

**Acceptance criteria**:
- **AC-1 (capture).** A project with `visual_enabled` on (default off) gets a full page screenshot of each unique URL path its test runs visit, at 1280×800.
  - **Paths:** this covers Python runner runs (single test case and batch) and workspace engine runs. Paths are deduped like the accessibility recorder (`normalizeHarvestPath`).
  - **Timing:** capture runs in `afterEach`, after the accessibility scan, in the test's own signed-in context. It never slows or changes the test's steps.
  - **Capture settings:** animations are disabled, the caret is hidden, and the project's `visual_mask_selectors` are masked. The page is captured again (up to 2 extra tries) until two shots match.
  - **Limits:** capture stops at `visual.max_pages` (default 10) or `visual.page_budget_ms` (default 30000). Skipped pages are listed with `error=budget`.
  - **Output:** each run writes `<run dir>/visual.json` and `<run dir>/visual-shots/*.png`. A stale `visual.json` is deleted before each run.
- **AC-2 (no impact on tests).** A capture failure never changes a run's functional result or fails a webhook.
  - A whole capture failure saves the report with `status=failed` and gate `NOT_SCANNED`.
  - A one-page failure only sets that page's `error`.
- **AC-3 (baselines).** Each page is identified by `(project_id, path_key, viewport)`. There is at most one active baseline per key.
  - **First capture:** when a page has no baseline, its first capture becomes version 1 and the page is `NEW`. `NEW` never fails the gate.
  - **Approving a change:** this creates the next baseline version from the report's current image. Older versions are kept, and `revert` makes the previous version active again.
- **AC-4 (diff).** Each captured page that has a baseline is compared pixel by pixel.
  - A pixel counts as changed when any RGB channel differs by more than `visual.pixel_tolerance` (default 16).
  - When the sizes differ, both images are padded to the larger canvas, the padding counts as changed, and `size_changed=true` is set.
  - A page is `CHANGED` when the changed share is above the project's `visual_threshold_percent` (default 0.1%). Otherwise it is `UNCHANGED`.
  - A `CHANGED` page keeps a diff image (changed pixels in red over a dimmed copy of the current image) and up to 10 changed regions.
- **AC-5 (AI triage).** After the report is saved, the top `visual.max_llm_pages` changed pages (default 10, largest change first) go to the vision LLM. It is one structured call per page, with role `analysis` and agent `visual_regression_agent`.
  - **Input:** the baseline, current, and diff images, cropped to the changed regions and at most 1024 px wide.
  - **Output:** `ai_verdict` (`likely_bug`, `intended_change`, `noise`, or `unknown`) and `ai_summary`.
  - **Failures:** any failure, including a model without vision, leaves `ai_verdict=unknown`.
  - **Effect:** triage never changes a page's status or the gate. `visual.ai_triage=false` turns triage off.
- **AC-6 (review).** A user with `Executions.edit` can approve or reject a `CHANGED` or `NEW` page in a succeeded report, or approve all changed pages at once.
  - **Approve:** saves the reviewer and time, and updates the baseline (AC-3).
  - **Reject:** keeps the baseline and marks the page `rejected`.
  - **Audit:** every review action is audit-logged.
  - **Superseded reports:** approving from an older report after a newer baseline exists still creates a new version from that report's image.
- **AC-7 (gate).** The gate is computed when the report is read, from the gate mode saved in the run's snapshot when it started and the pages' current review state.
  - **`off`:** always `PASS`.
  - **`warn` and `block`:** `WARN` or `BLOCKED` while any `CHANGED` page is `pending` or `rejected`, else `PASS`.
  - **Not scanned:** a disabled project, a failed capture, or a missing report gives `NOT_SCANNED`, never a pass.
  - **Functional result:** `ExecutionResult.status` never changes because of the gate.
- **AC-8 (CI gate route).** `GET /api/v1/projects/{id}/visual/gate` takes exactly one of `execution_id` or `batch_id` (422 otherwise).
  - **Batches:** a batch returns its worst run, in the order BLOCKED, WARN, NOT_SCANNED, PASS.
  - **Auth:** callers use a user session with `Executions.view`, or `X-Webhook-Secret`.
- **AC-9 (standalone check).** `POST /api/v1/projects/{id}/visual/scans` takes `{paths, include_login}` and works like the standalone accessibility scan:
  - It uses the same page checklist, the same origin rule (422 otherwise), and the same `max_pages` cap.
  - Only one check can be active per project (409 otherwise).
  - The status moves from queued to running to succeeded or failed. A check that runs longer than 15 minutes is marked failed with `timeout`.
  - Login is only allowed on safe test environments (409 otherwise). It uses the same generic login as the accessibility scan.
- **AC-10 (UI).**
  - **Execution details:** a Visual Regression section with the gate badge, counts, and one row per page. Each row shows the status, change %, AI verdict, and summary.
  - **Review panel:** side by side, diff, and slider views, with Approve and Reject buttons and an Approve all button.
  - **Project dashboard:** a Run visual check button, a list of past checks, and a list of baselines with revert.
  - **Images:** loaded with the user's token, so they never appear at a public URL.
- **AC-11 (reports).** HTML and PDF reports have a Visual Regression section with the gate, counts, and diff thumbnails of changed pages. JUnit adds `testsuite name="visual"`, where a changed page that is not approved is a `<failure>`.
- **AC-12 (settings).**
  - **Project settings:** `visual_enabled`, `visual_gate_mode` (`off`, `warn`, or `block`, default `warn`), `visual_threshold_percent` (0 to 100), and `visual_mask_selectors` (up to 20 selectors). They are saved in each run's snapshot, so a later change never rewrites old gates.
  - **Global switch:** `visual.enabled=false` (env `VISUAL_ENABLED`) turns off capture on the whole server. Standalone checks then return 409.
- **AC-13 (security).**
  - **Image routes:** serve only file names recorded on the report or baseline, checked to stay inside the project's visual folder. Anything else returns 404.
  - **Credentials:** they reach the browser only as `TARGET_USERNAME` and `TARGET_PASSWORD` environment variables.
  - **Masking:** the masked selectors are the way to keep sensitive on-screen data out of screenshots.

## Decision

Add a separate `VisualRegressionAgent` graph node and `VisualRegressionService`. Their input comes from a new browser hook, `visual-capture.ts`, which shares the accessibility URL recorder and runs on both runners and in a standalone template. The diff runs in Python with Pillow and numpy, so baselines never leave the backend. A vision LLM adds a verdict that is for information only.

## Rationale

See [rationale.md](rationale.md).

## Feature design

### Files
| Area | Files |
|---|---|
| Browser hook | `backend/playwrightt/lib/visual-capture.ts`, `visual-standalone-scan.ts` |
| Diff | `backend/services/visual_diff.py` |
| Domain | `backend/models/visual.py` |
| Persistence | `backend/repository/visual_repository.py`, `postgres_visual_repository.py`, `db_models.py`, an alembic migration |
| Service | `backend/services/visual_regression_service.py`, `visual_scan_service.py`, `visual_triage_service.py`, `visual_report_section.py` |
| Agent | `backend/agents/visual_regression_agent.py`, `backend/prompts/agents/visual_regression/` |
| API | `backend/main.py` routes, `backend/schemas/visual_dto.py` |
| UI | `frontend/js/visual.js`, `api.js`, `index.html`, `app.js`, `styles.css` |

### Storage
Images are kept under `visual.storage_dir` (default `backend/playwrightt/artifacts/visual`):
- `<project>/baselines/<baseline id>.png`
- `<project>/reports/<report id>/current/<hash>.png`
- `<project>/reports/<report id>/diff/<hash>.png`

The run folder is reused by the next run of the same test case, so current shots are copied out of it when the report is processed.

### Graph
`execution → execution_analysis → (self_healing) → accessibility → visual_regression → bug_reporting → report`. The new state field `visual_results` is owned only by the Visual Regression Agent.

## Build plan

1. Slice 1: config, settings, diff, models, the JSON repo, the Python runner capture, the service and agent, the execution and review routes, and the execution section UI.
2. Slice 2: the gate and the CI route, batch and webhook paths, the workspace engine, and `capture-settings`.
3. Slice 3: vision LLM triage.
4. Slice 4: standalone checks and the baselines list.
5. Slice 5: report sections, Postgres and the migration, the delete cascade, and docs.

## Consequences

- Visual capture opens each page a second time after the test, which adds up to `visual.page_budget_ms` to each test. It is therefore off by default.
- Pixel diffs are sensitive to dynamic content. Masks and the threshold are how a project tunes this, and the AI verdict `noise` helps reviewers. Neither auto-approves.
- Baseline images grow with pages and versions. A retention policy is a follow-up.

## Follow-up

- [ ] More viewports (tablet and mobile) as a project setting.
- [ ] Bug drafts from rejected changes.
- [ ] Baseline retention and cleanup.
- [ ] Per-element (component) baselines.
