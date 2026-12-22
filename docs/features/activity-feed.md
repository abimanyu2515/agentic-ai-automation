# Dashboard activity feed

Both dashboards have an **Activity** card: a "who did what, when" timeline of the meaningful things that happened in a project. Designed in [spec dashboard-activity-feed](../specs/dashboard-activity-feed/index.md). The two read routes are in [api.md](../api.md#get-the-project-activity-feed).

## Where it shows

| Dashboard | Place | Entries |
|---|---|---|
| Project dashboard (`/projects/{id}/dashboard`) | Its own full width row after Workflow progress | That project only, described as "Whole project". The release and cycle tabs do not change it. |
| All projects (`/dashboard`, Superadmin and Admin) | The half row beside Recent executions. The Execution summary sits below them. | Every existing project you can open, each entry starting with its project name |

## What an entry shows

- **Summary**: one plain line written by the server, such as "Run of US01-TC01 passed in 12 s". A summary never holds credentials, test data values, script text, record ids, or raw error text.
- **Actor**: the user's full name, else their email. Work nobody started by hand shows its source instead: `Self healing`, `Jira`, `Workspace`, `Bug reporting agent`, or `Execution agent`. Anything else shows `System`.
- **Time**: relative ("5 minutes ago"). Hover for the exact time.
- **Category**: Authoring, Approvals, Runs, or Quality.
- **Outcome**: run and batch finish entries carry a coloured Passed, Failed, or Error.
- **Link**: when the entry is about a record, its summary opens that page (the run, the batch, the requirement's scenarios or test cases, the bug, the object repository). A record deleted since then opens that page's own not found state. Entries without a record are plain text.

## How it behaves

- Shows 20 entries, newest first. **Load more** fetches the next 20 older ones, and hides when there are none.
- Refreshes every 30 seconds and when the window gets focus, so new entries appear at the top without a reload. It does not refresh while the browser tab is hidden.
- First load: a loading state, then either the entries, "No activity yet…", or an error with **Retry**. When a later refresh fails, the shown entries stay with a small "Couldn't refresh" note until the next success.
- You only ever see entries from projects you can open. Entries of a deleted project disappear from the all projects card.

## Where entries come from

Entries are rows of the existing `audit_logs` table. A row is a feed entry only when all three hold:

1. its `(action, module)` pair is in `FEED_EVENTS` in `backend/services/activity_feed.py`,
2. it has a `summary`,
3. it has a `project_ref` (the project id, kept even on the JSON provider, where `project_id` stays empty).

So login, logout, users, roles, permissions, project assignments, object repository page and element edits, golden dataset changes, approval resets, and every row written before the feed was released never appear. There is no backfill.

New call sites write through `record_feed_event`, which uses its own database session and never raises: a failed write logs a warning and the action it describes still succeeds.

## Event catalog

| Category | Event | action, module | Summary | Actor |
|---|---|---|---|---|
| Authoring | Requirement added | `CREATE`, `REQUIREMENT` | Added requirement {title} | user |
| Authoring | Requirements imported from a file | `IMPORT`, `REQUIREMENT` | Imported {n} requirements from {file} | user |
| Authoring | Requirement imported from Jira | `IMPORT`, `REQUIREMENT` | Imported requirement {key} from Jira | user |
| Authoring | Scenarios generated | `GENERATE`, `SCENARIO` | Generated {n} scenarios for {requirement} | user |
| Authoring | Test cases generated | `GENERATE`, `TESTCASE` | Generated {n} test cases for {requirement} | user |
| Authoring | Test case edited (a value really changed) | `UPDATE`, `TESTCASE` | Edited test case {id} {title} | user |
| Authoring | Script edited (it really changed) | `UPDATE`, `PLAYWRIGHT` | Edited the script of {id} | user |
| Authoring | Script generated (page or background job) | `GENERATE`, `PLAYWRIGHT` | Generated a {framework} script for {id} | user |
| Approvals | Scenario approved or rejected | `APPROVE` / `REJECT`, `SCENARIO` | Approved (Rejected) scenario {title} | user |
| Approvals | Test case approved or rejected | `APPROVE` / `REJECT`, `TESTCASE` | Approved (Rejected) test case {id} {title} | user |
| Runs | Run started (not part of a batch) | `RUN_START`, `EXECUTION` | Started a run of {id} | user |
| Runs | Run finished (not part of a batch) | `RUN_PASS` / `RUN_FAIL` / `RUN_ERROR`, `EXECUTION` | Run of {id} passed (failed) in {duration}, or stopped with an error | user who started it, else `Workspace` |
| Runs | Batch started | `BATCH_START`, `BATCH` | Started a batch run of {n} test cases | user |
| Runs | Batch finished | `BATCH_FINISH`, `BATCH` | Batch run finished: {p} passed, {f} failed, {s} skipped | user who started it |
| Runs | Batch stopped | `BATCH_ERROR`, `BATCH` | Batch run stopped with an error | user who started it |
| Quality | Accessibility, visual, object repository scan | `SCAN`, `ACCESSIBILITY` / `VISUAL` / `OBJECT_REPOSITORY` | Ran an accessibility (visual) scan of {n} pages; Ran an object repository scan: {a} added, {u} updated, {m} marked missing | user, else `Execution agent` |
| Quality | Visual baseline decision | `APPROVE` / `REJECT` / `REVERT`, `VISUAL` | Approved (Rejected, Reverted) the visual baseline of {page}; Approved {n} visual baselines | user |
| Quality | Locator heal | `HEAL_APPLIED` / `HEAL_REVERTED`, `OBJECT_REPOSITORY` | Self healing updated a locator on {page} (undid a locator change on {page}) | `Self healing` |
| Quality | Locator heal decision | `HEAL_ACCEPTED` / `HEAL_REJECTED`, `OBJECT_REPOSITORY` | Accepted (Rejected) a locator heal on {page} | user |
| Quality | Script heal | `SCRIPT_HEAL_APPLIED` / `SCRIPT_HEAL_REVERTED`, `TESTCASE` | Self healing repaired the script of {id} (restored the old script of {id}) | `Self healing` |
| Quality | Script heal decision | `SCRIPT_HEAL_ACCEPTED` / `SCRIPT_HEAL_REJECTED`, `TESTCASE` | Accepted (Rejected) a script heal of {id} | user |
| Quality | Jira story created | `JIRA_CREATE`, `SCENARIO` | Jira created issue {key} for scenario {title} | `Jira` |
| Quality | Jira retest | `JIRA_UPDATE`, `TESTCASE` | Jira marked {key} for retest on {id} | `Jira` |
| Quality | Bug filed | `SUBMIT`, `BUG_REPORT` | Filed bug {key} in Jira for {id}; Linked bug for {id} to existing Jira issue {key} | user, auto submit `Bug reporting agent` |

A batch writes one start and one finish (or error) entry; its member runs write none. `backend/tests/test_activity_feed_events.py` fails when a catalog pair has no writer in the code.

## Adding an event

1. Add a template to `_TEMPLATES` and the `(action, module)` pair to `FEED_EVENTS` in `backend/services/activity_feed.py`.
2. Write it at the call site through `record_feed_event` (or a `record_*` helper beside it), passing `summary`, the project id, the record, and either the user id or an actor label.
3. Update the catalog above.
