# Visual Regression Agent

Spec: [0013](../specs/0013-visual-regression-agent/index.md). API: [api.md](../api.md#visual-regression). Agent: [agents.md](../agents.md#12b-visualregressionagent).

## What it does

The Visual Regression Agent checks whether the project's pages still look the way a person last approved. It takes a full page screenshot of each page a test visits and compares it pixel by pixel with that page's approved **baseline**. Pages that changed wait for a person to approve or reject them, and each run gets a release gate that CI can read. A vision LLM looks at changed pages and says whether the change looks like a bug, an intended change, or noise. This is only a hint for the reviewer: the AI never approves a change and never changes the gate.

Visual regression is **off by default**, because it opens each visited page once more after the test. Turn it on in project settings.

## How a page is judged

1. **Capture.** After the test, each page it visited is opened again in the same signed-in browser, at 1280×800. The agent then takes a full page screenshot:
   - animations are disabled and the caret is hidden;
   - the project's mask selectors are blanked out;
   - the shot is retaken until two shots match.

   Capture stops at `visual.max_pages` pages (default 10) or `visual.page_budget_ms` of capture time (default 30 seconds). Pages over either limit show as skipped.
2. **First capture.** A page with no baseline gets this screenshot as version 1 and shows **New baseline**. That never fails the gate.
3. **Compare.** A pixel counts as changed when any colour channel differs by more than `visual.pixel_tolerance` (default 16). A page is **Changed** when the changed share of its pixels is above the project's threshold (default 0.1%). A page whose height changed counts the extra area as changed.
4. **Triage.** After the run is saved, up to `visual.max_llm_pages` changed pages (largest change first) are sent to the vision LLM with the baseline, the new capture, and the diff, cropped to the changed area.

A capture failure never changes a test's result.

## Reviewing changes

Open an execution and find the **Visual Regression** section. Each page shows its result, the share of pixels that changed, and the AI's verdict and summary. **Review** opens three views:

* **Side by side**: the baseline next to this run's capture.
* **Diff**: changed pixels in red over a dimmed copy of the capture.
* **Slider**: the capture over the baseline, revealed with a range control.

**Approve as new baseline** makes this capture the next baseline version, so later runs compare against it. **Reject change** keeps the baseline, and the page keeps failing the gate. **Approve all** approves every change still waiting for review. Every review is written to the audit log.

## Baselines

The project dashboard's **Visual regression** card lists each page's active baseline with its version. **Show** displays the image. **Revert** makes the previous version active again, for example after approving a change by mistake. Older versions are kept, but the image of a replaced version is removed 7 days after it was replaced. After that you can't go back to it.

## Standalone checks

**Run visual check** on the project dashboard captures chosen pages without a test. The dialog lists the same pages as the accessibility scan: the target URL, object repository pages, and pages named in test cases. You can untick pages and add paths on the target URL. **Include pages behind login** uses the same generic login as the accessibility scan, and only on projects marked as a safe test environment. Only one check can run per project, and a check that runs longer than 15 minutes is stopped.

## The release gate in CI

```
GET /api/v1/projects/{project_id}/visual/gate?execution_id=...
GET /api/v1/projects/{project_id}/visual/gate?batch_id=...
```

Send the `X-Webhook-Secret` header. The gate is computed when it is read, so CI can poll again after a reviewer approves:

| Gate mode | Result |
|---|---|
| `off` | Always `PASS` |
| `warn` | `WARN` while any changed page is waiting for review or was rejected, else `PASS` |
| `block` | `BLOCKED` in the same case, else `PASS` |

A run with no visual report (capture off, or a run before the feature existed) and a failed capture are `NOT_SCANNED`, never a pass. A batch returns its worst run. The gate never changes a test's pass or fail result.

## Project settings

| Setting | Values | Default | Effect |
|---|---|---|---|
| `visual_enabled` | on, off | off | Capture pages during test runs |
| `visual_gate_mode` | `off`, `warn`, `block` | `warn` | How unreviewed changes affect the gate |
| `visual_threshold_percent` | 0 to 100 | 0.1 | Share of pixels that must differ for a page to count as changed |
| `visual_mask_selectors` | up to 20 CSS selectors | none | Elements blanked out in every screenshot |

Each run uses the settings it started with. Use masks for clocks, counters, ads, avatars, and any sensitive data shown on a page, because screenshots are stored.

## Reports

HTML and PDF reports (both engines) get a **Visual Regression** section when the run has a visual report. It shows the gate, counts, each page's result, and diff thumbnails of up to 6 changed pages. JUnit files add `testsuite name="visual"`, with one test case per page. A changed page that is not approved is a `<failure>`.

The JUnit download rebuilds the visual suite from the live report each time, so a page approved after the run stops being a failure. The saved file on disk is not rewritten. The HTML and PDF reports are still written once, when the run ends, so their gate and review labels show the state at that moment.

## Storage

Images are run files (spec 0026): on this machine under `data/run_files/`, or in Supabase Storage. Captures and diffs are removed after `storage.retention_days` (7 days). An active baseline never expires. When its image can't be read, the page shows an error and keeps its baseline. You can't approve a change after its capture was removed, so review changes within those days. Images from before this change are still read from `visual.storage_dir` (default `frontend/artifacts/visual`).

Images are served only through the authenticated image routes, and only for files a report or baseline records. Reports and baselines are stored in `backend/database/visual_store.json`, or in the `visual_reports` and `visual_baselines` tables with PostgreSQL. Deleting a project removes its reports, baselines, and images.

## Configuration

The `visual:` section of `backend/config/default_config.yaml` has these keys:
- `enabled`
- `viewport_width`, `viewport_height`
- `max_pages`, `page_budget_ms`
- `pixel_tolerance`, `max_regions`
- `ai_triage`, `max_llm_pages`, `llm_timeout_seconds`
- `storage_dir`
- `webhook_payload_max_bytes`
- `scan_stale_after_seconds`

`VISUAL_ENABLED`, `VISUAL_MAX_PAGES`, `VISUAL_PAGE_BUDGET_MS`, and `VISUAL_AI_TRIAGE` override them. `enabled=false` turns off capture on the whole server, and standalone checks then return `409`. AI triage uses the `analysis` LLM role. If that model does not support images, every verdict is `unknown`.

## Not covered yet

* Tablet and mobile viewports.
* Bug drafts from rejected changes.
* Baseline retention and cleanup.
* Per-component baselines.

See the spec's follow-ups.
