# 0021. Dashboard activity feed: rationale

## Context

The dashboards show numbers and the latest runs, but not what happened: who imported requirements, who approved what, which runs finished, what the self healing agents changed. A QA lead has to open each page to find out what moved since yesterday.

Three event sources already exist, none fit as is:
- `audit_logs` (SQL; the SQLite fallback in JSON mode) is written by about 24 call sites, mostly admin actions (login, users, roles) plus scans, heals, Jira sync, and approval status changes. It does not record requirement imports, generation, test case field edits, runs, batches, or bug filing. In JSON mode `log_audit` moves `project_id` into `field_changes` (no SQL project row), so a per project read cannot filter on the column.
- The live agent panel (`agent_activity.py`) is in memory and lost on restart.
- Records carry timestamps (executions, approvals) but often no actor, and the JSON store cannot be queried across types cheaply.

Constraints: JSON store default with PostgreSQL optional; every read route checks login and project access (spec 0020); compliance documents track retention with a drift test (spec 0018); approvals already have an audit entry (spec 0015) that must not be weakened.

## Options considered

### Option 1: Extend `audit_logs` (chosen)
Add nullable columns for project key, link target, summary, and automatic actor; add the missing audit calls; read an allow list of `(action, module)` pairs.

**Pros**: one write path and one store; the audit trail gains the workflow events too; existing indexes and sessions; works in JSON mode through the SQLite fallback.
**Cons**: feed and audit share retention; a wide table mixes admin and workflow rows; the allow list must stay in sync with call sites.

### Option 2: New `activity_events` table
A separate table written by a `record_event` service, with its own retention.

**Pros**: clean separation from compliance audit; free to prune.
**Cons**: a second event store; most call sites would write both; a migration on both providers anyway.

### Option 3: Derive at read time
Union recent rows from executions, requirements, scenarios, and test cases by timestamp.

**Pros**: no new writes.
**Cons**: no actor for many rows; approvals lose their moment once a status changes again; fights the JSON store and the repository abstraction.

## Rationale

The feed's events are the same events an audit trail should hold, and the current trail is missing most of them; writing them once into `audit_logs` fixes both gaps with one call per event. Option 2 would double every write for a separation nobody asked for, and the engineer chose no extra retention rule, which removes its main advantage. Option 3 cannot name who did something, which is the core of a team timeline.

`project_ref` without a foreign key is the smallest change that makes JSON mode work without changing what `project_id` means. A stored `summary` keeps the read path to one query and never exposes `field_changes`; the cost (old names in old entries) is acceptable for a timeline. Polling every 30 seconds was chosen over a stream because the backend has no fan out mechanism today and a dashboard tolerates half a minute of delay.

Decisions made in design without asking:
- New call sites use `record_feed_event` with its own session (the `default_audit` pattern), not the request session: background threads have none, and a failed request session must not be reused. Runner up: pass `db` where the route has it, which saves a connection but splits the pattern.
- Run outcomes are separate actions (`RUN_PASS`, `RUN_FAIL`, `RUN_ERROR`) so the read path derives `outcome` without reading `field_changes`. Runner up: one `RUN_FINISH` with the status in `field_changes`.
- Generation events count once per call ("Generated 5 scenarios"), not once per record, to keep the feed readable.
- Cursor is `(timestamp, id)` encoded opaquely; offset paging would repeat entries as new ones arrive.
- Test case and scenario links open the list page filtered by requirement, since there is no per record page; the requirement id rides in `field_changes` so no column was added for it.
