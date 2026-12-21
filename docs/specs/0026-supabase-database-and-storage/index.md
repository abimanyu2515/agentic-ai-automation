# 0026. Move the database and all run files to Supabase, with a 7 day file limit

**Date**: 2026-12-17
**Status**: In Progress

## Summary

The app moves from the local PostgreSQL database to a hosted Supabase one, starting with empty tables. Every file a test run makes (screenshots, videos, traces, visual and accessibility images, and reports) is copied to private Supabase Storage and deleted 7 days later. Only the approved visual baselines in use are kept, because new runs are compared with them. Results and failure analysis stay in the database, so an old run still opens and says its files were removed.

## Requirements

**User stories**:
- As a tester, I want screenshots, videos, and reports of recent runs to open from the app wherever they are stored, so that I can see why a run failed.
- As an admin, I want run files to delete themselves after 7 days and stay inside the Free plan's 1 GB, so that nobody has to clean up by hand.
- As a developer, I want automated tests to stay away from Supabase, so that a test run can never change real data.

**Acceptance criteria**:

Database
- **AC-1 (the app runs on Supabase)**: with `DATABASE_URL` set to the Supabase session pooler (port 5432), the backend starts, seeds roles and users, and a project can be created, run, and read back. The connection is encrypted with both drivers, `psycopg2` and `pg8000`.
- **AC-2 (schema under Alembic)**: `alembic current` on Supabase shows the head revision, and the schema comparison (see *Schema comparison*) finds no difference from a local PostgreSQL database at the same revision. No table is dropped.
- **AC-3 (connection limit)**: one backend process opens at most 10 database connections to Supabase.
- **AC-4 (no secrets in logs)**: the database password and the Supabase secret key never appear in a log line, an error answer, a test script's environment, or the browser.
- **AC-5 (database not reachable)**: when Supabase can't be reached or is paused, startup stops with a message that says so. While running, a request answers 503 with `Retry-After: 5`, not 500.
- **AC-6 (tables are private)**: the Supabase public web API (the Data API) is off, every table in `public` has row level security on, and a test fails when a new migration creates a table without it. The test scans the migration files, so it needs no PostgreSQL and is never skipped.

Files
- **AC-7 (every run file is stored)**: after a run on any path (graph, batch, Next.js workspace, standalone visual or accessibility scan), each file kind in the *File kinds* table has a `run_files` row and reaches Supabase Storage. Live preview frames (`live-*.png`) are never uploaded.
- **AC-8 (runs never wait)**: the run's result is saved before any upload starts. A slow or failed upload never changes the result or its duration.
- **AC-9 (no lost evidence)**: a second run of the same test case that starts right after the first doesn't change or remove the first run's files.
- **AC-10 (access)**: every file is read through the app's current addresses, with the same login and project checks as today. The bucket is private, and no Supabase address or key reaches the browser. Videos can be moved forward and back.
- **AC-11 (upload failure)**: a failed upload is tried again with growing waits, and again after a restart. Until it succeeds the local copy is kept and served, up to the file's expiry.
- **AC-12 (local copies)**: the local copy of a stored file, and the original run folders, are removed 24 hours after the run. A run in progress, saved browser sessions, and files not yet stored are never removed.

Cleanup
- **AC-13 (7 days)**: a file is deleted from storage and local disk within about an hour of being 7 days old, while the backend is running. After downtime, the first check catches up.
- **AC-14 (baselines)**: an active visual baseline never expires and is never deleted to free space. A replaced version expires 7 days after it was replaced. When a baseline file can't be downloaded, the comparison reports an error and never adopts a new baseline.
- **AC-15 (space limit)**: above 80 percent of the quota a warning is logged. Above 90 percent the oldest files are deleted, even before 7 days, until use is at or below 80 percent.
- **AC-16 (expired message)**: a run whose files were removed still shows its result, steps, and analysis. Where the files were, the page says "Removed after 7 days", or "Removed early to free space" for files deleted under AC-15. A run that never captured a file keeps today's "not available" text.
- **AC-17 (expired reports)**: opening the PDF, HTML, or JUnit report of an expired run builds it again from the database, and the rebuilt file is not stored. PDF and HTML reports carry the note "Screenshots were removed after 7 days". JUnit has no images and needs no note.
- **AC-18 (deleting runs and projects)**: deleting a run or a project makes its files unreachable at once and deletes them from storage at the next check, baselines included.

Operation
- **AC-19 (storage card)**: Admin and Superadmin users see a Storage card on the settings page: space used and the quota, files waiting, files failing, and the last cleanup. Other roles get 403 from its route and don't see the card.
- **AC-20 (tests stay local)**: pytest never connects to Supabase, whatever `.env` says, and stops with a clear message when its database address is a Supabase one. The browser tests refuse to run against a backend that uses Supabase.
- **AC-21 (old local data)**: one command moves old run files, reports, and saved project passwords into a dated backup folder. It deletes nothing and doesn't touch the local PostgreSQL database.
- **AC-22 (local option)**: with `STORAGE_PROVIDER=local` the same expiry, messages, and card work on local disk without Supabase. This is the default.
- **AC-23 (documents)**: the compliance documents, `docs/api.md`, and the README match the new behavior, and `test_compliance_docs.py` passes.

## Decision

**Chosen option**: Option 1: keep the app's own data layer, point it at Supabase, and add a small file service with one tracking table.

SQLAlchemy and Alembic stay as they are and connect through the Supabase session pooler. A new run file service copies each file at the end of a run, uploads it in the background with `httpx`, serves it through the backend, and deletes it on schedule from a worker inside the backend.

**Implementation skills**: `supabase` (`supabase/agent-skills`, `.claude/skills/supabase/`) · `supabase-postgres-best-practices` (`supabase/agent-skills`, `.claude/skills/supabase-postgres-best-practices/`)

## Feature design

### Data model

One new table, `run_files`. One SQLAlchemy repository (`backend/repository/run_file_repository.py`, sessions from `data_session()`) serves both providers. The JSON provider uses its SQLite fallback, so add the table to `sqlite_schema_baseline.json` with the `--write-baseline` command.

| Column | Type | Rules |
|---|---|---|
| `id` | uuid | Primary key |
| `project_id` | uuid | Required. No foreign key, so the row outlives a deleted project until its file is gone |
| `owner_type` | string(30) | Required: `execution`, `visual_report`, `accessibility_report`, `visual_baseline` |
| `owner_id` | uuid | Required |
| `kind` | string(30) | Required, see *File kinds* |
| `file_name` | string(255) | Required. The name the app already uses in its addresses |
| `object_path` | string(300) | Required, unique: `{project_id}/{id}{extension}` |
| `content_type` | string(100) | Required |
| `size_bytes` | bigint | Required |
| `status` | string(20) | Required: `pending`, `stored`, `failed`, `skipped`, `expired` |
| `attempts` | integer | Required, default 0 |
| `last_error` | text | Optional. An error class and HTTP status only, never a URL or key |
| `created_at` | timestamp with time zone | Required. When the file was first captured |
| `expires_at` | timestamp with time zone | Optional. Empty means an active baseline |
| `deleted_at` | timestamp with time zone | Optional. When the stored file was deleted |

- One owner has many files. Unique index on (`owner_type`, `owner_id`, `kind`, `file_name`).
- Indexes: (`status`, `expires_at`) for cleanup and (`project_id`) for project deletion.
- The object name uses the row id, because Storage restricts the characters allowed in names.
- A file was removed early when `deleted_at` is set and is before `expires_at`. That is how AC-16 picks its text. In every other case the reason is age.

### File kinds

| Kind | Owner | Captured from | Expires |
|---|---|---|---|
| `screenshot` | execution | Step screenshots and `failure-screenshot.png` | 7 days |
| `video`, `trace` | execution | The result's video and trace paths | 7 days |
| `report_html`, `report_pdf`, `report_junit` | execution | `ReportService` and the professional report generator | 7 days |
| `visual_current`, `visual_diff` | visual_report | `VisualRegressionService` | 7 days |
| `visual_baseline` | visual_baseline | `VisualRegressionService` | Never while active, then 7 days after it is replaced |
| `a11y_shot` | accessibility_report | `a11y-shots/` in the run folder | 7 days |

Not covered: batch HTML reports (built on each request today, and still are), uploaded knowledge files, the vault, saved browser sessions, and helper files such as `harvest.json`.

### States

`pending` → `stored` → `expired`

- `pending` → `failed` after 5 attempts. `failed` is tried again at every hourly check, and can still become `stored`.
- `pending` → `skipped` when the file is over 50 MB, or when active baselines alone hold the quota above 90 percent. A skipped file is served from local disk until it expires. A baseline skipped for lack of space is tried again at every hourly check, because it never expires.
- `pending`, `failed`, and `skipped` → `expired` at `expires_at`.
- Capturing a file again (reports are rebuilt after failure analysis) replaces the content of the same row and sets it back to `pending`. `created_at` and `expires_at` don't change. A row past its `expires_at` is never captured again; AC-17 rebuilds reports on request instead.

### Components

- **`backend/services/file_storage.py`**: the storage interface (`upload`, `open` with an optional byte range, `delete`, `list`) and two versions. `SupabaseFileStorage` uses `httpx` against `/storage/v1` with the secret key in the `apikey` header. `LocalFileStorage` uses local disk. Tests use an in memory fake.
- **`backend/services/run_file_service.py`**: capture, read, relink, expire, rebuild check, and the storage status.
- **`backend/services/run_file_worker.py`**: two upload threads and the hourly check, following the patterns of `failure_analysis_queue.py` and `healing_digest_worker`.

**Capture.** At the end of a run, before the same test case can run again, the service copies each file to `data/run_files/{object_path}` and adds a `pending` row. The copy is needed because the Python runner overwrites the test case's folder on its next run. Capture never raises. It replaces `publish_screenshots` and its copy into `frontend/public/artifacts/`. `relink_screenshots` becomes `relink(old_id, new_id)`, which changes `owner_id`. For workspace runs, capture happens when FastAPI handles the engine's webhook.

**Upload.** Jobs carry the row id only. Uploads overwrite the same object path (`x-upsert`). One lock per row id covers capture and upload, so a report rebuilt during an upload can't be marked stored with old content. Waits between attempts: 1, 5, 15, and 60 minutes. Startup queues every `pending` and `failed` row.

**Read.** Check access, find the row, serve the local copy if it exists, otherwise stream from storage. `Range` headers work in both cases. The route ends its database session before it starts sending the file (`end_request_session()`, spec 0022), so open videos hold no connection. Every reader uses the service, not a saved path. That includes the FastAPI file routes, the Next.js artifact routes, Jira report uploads, bug report attachments, visual triage, visual approval, and baseline comparison.

**Bug drafts.** `BugReport.attachments` holds local paths today. New drafts hold `run_file:{id}` references. If the files have expired when a person approves the draft, the bug is still filed, with the line "Evidence was removed after 7 days".

**Hourly check.** Starts 30 seconds after startup, then runs every hour. Steps run in this order, each in its own `try`:
1. Expire: for every row whose `expires_at` has passed, whatever its status, delete the object (in groups of 100) and the local copy, then set `expired` and `deleted_at`. A missing object counts as deleted. If the delete call fails, the rows stay as they are for the next check.
2. Free space (AC-15): space used is the sum of `size_bytes` over `stored` rows. Delete `stored` rows that have an `expires_at`, oldest `created_at` first, one file at a time until use is at or below 80 percent. The upload worker also runs this step first when used space plus the file it is about to send would go above 90 percent.
3. Retry `failed` uploads, and `skipped` baselines that fit within 50 MB.
4. Remove local copies of `stored` files older than 24 hours, then original run folders older than 24 hours. Skip runs listed in `active_executions.json`, `sessions`, `.validation`, `visual`, and `default`. If the active list can't be read, skip every run folder.
5. Once a day: list the bucket and delete objects older than 24 hours that have no row. Delete `expired` rows whose run, report, or baseline no longer exists, or whose project is deleted.

**Available, removed, or never captured.** Decided on every read, not by the hourly check. A row is available when its status isn't `expired` and its `expires_at` is empty or in the future. Any other row means removed. No row means never captured. Rows are kept as long as their run exists, so the reason is never lost.

### API surface

Existing file addresses don't change. They gain two answers: `410` with `{"code": "FILE_EXPIRED", "reason": "age" | "space", "removed_at"}`, and `503` with `{"code": "STORAGE_UNAVAILABLE"}`.

| Endpoint | Method | Key inputs | Key outputs | Auth | Key errors |
|---|---|---|---|---|---|
| `/api/v1/projects/{project_id}/executions/{execution_id}/files` (new) | GET | ids | `items[]`: `kind`, `file_name`, `state` (`available`, `removed_age`, `removed_space`), `url`, `size_bytes`, `expires_at`. Beside the list: `retention_days` | `Executions.view` on the project | 403, 404 |
| `/api/v1/settings/storage` (new) | GET | none | `provider`, `database` (`local` or `supabase`), `used_bytes`, `quota_bytes`, `pending`, `failed`, `last_cleanup_at`, `last_cleanup_error` | Admin or Superadmin | 403 |
| Screenshot, video, trace, accessibility, and visual image routes (existing) | GET | ids, name, `Range` | The file, `200` or `206` | As today | 404, 410, 503 |
| `.../pdf`, `.../html`, `.../junit` (existing) | GET | ids | The stored file, or a rebuilt one after expiry | As today | 404, 503 |
| `.../visual/reports/.../approve`, `.../visual/baselines/{id}/revert` (existing) | POST | ids | As today | As today | 409 `IMAGE_EXPIRED` |

- HTML reports keep `REPORT_HEADERS`, and other files keep `_ARTIFACT_HEADERS`.
- The Next.js routes under `/api/artifacts/` read `public/artifacts/` only for a run that is still in progress, including its live frames. For every other run they forward to FastAPI with the caller's cookie and `Range` header, and pass the answer on as a stream. They never read `data/run_files/`, because only the database knows those names.

### Value sourcing

| Action | Value produced or displayed | Source |
|---|---|---|
| Capture | `project_id`, `owner_id` | The execution, visual report, accessibility report, or baseline being saved |
| Capture | `expires_at` | `created_at` plus `storage.retention_days`. Empty for an active baseline |
| Baseline replaced | Old version's `expires_at` | The time of replacement plus `storage.retention_days` |
| Baseline reverted | `expires_at` of the reactivated version | Cleared. The version it replaces gets a new expiry |
| Capture | `content_type` | A fixed map by extension: png, jpg, webm, zip, html, pdf, xml |
| Read by a saved path (`screenshot_path`) | Which row | Execution id, `kind`, and the base name of the path, falling back to `failure-screenshot.png` |
| Storage card | `used_bytes`, `pending`, `failed` | Sums and counts over `run_files` |
| Storage card | `quota_bytes` | `storage.quota_mb` |
| Storage card | `last_cleanup_at`, `last_cleanup_error` | Worker memory. Shows "Not yet since the last restart" when empty |
| Storage card | `database` | The host of `DATABASE_URL`: `supabase` when it ends in `supabase.co` or `supabase.com`, otherwise `local` |
| Expired text | The number of days | `storage.retention_days`, sent with the file list |
| Expired text | Age or space | `space` when `deleted_at` is before `expires_at`, otherwise `age` |
| `410` answer | `removed_at` | `deleted_at`, or `expires_at` when the hourly check hasn't run yet |
| File list | `url` | The existing app address for that kind. Empty for a removed file |
| Capture again | `size_bytes` | Measured from the new content each time |
| Rebuilt report | Content | The execution, test case, and analysis in the database |

### Key invariants

- A file is deleted through the Storage API, never with SQL. Deleting the database record of a stored object leaves the real file behind.
- A local copy is deleted only when its row is `stored`, or when the file expires.
- Cleanup never selects a row with an empty `expires_at`, except when its project was deleted (deletion sets `expires_at` to now).
- Deleting a run sets `expires_at` to now for files it owns and for its visual and accessibility reports.
- No database session is held open during a network call to Storage (spec 0022).
- The upload worker and the hourly check run in one backend process. Running several workers needs a shared lock first.

### Security model

- The bucket `run-files` is private with no access policies. Only the backend, using the secret key, can read or write it.
- The backend connects as the table owner, so row level security doesn't limit it. Row level security without policies blocks everyone else.
- The migration switches row level security on for `run_files` and for `alembic_version`, which `alembic stamp` creates without it.
- `SUPABASE_SECRET_KEY` and `DATABASE_URL` stay in `.env` and are never added to `execution.env_passthrough` or a `NEXT_PUBLIC_` variable.
- The engineer confirmed that run files show only test data. The database also holds staff names, emails, and password hashes, so `providers.md` lists those for Supabase.

### Configuration required

Secrets and machine values in `.env`:
- `DATABASE_URL`: the session pooler address, with `sslmode=require`.
- `DB_POOL_SIZE=5` and `DB_MAX_OVERFLOW=5`: the limit behind AC-3.
- `STORAGE_PROVIDER`: `local` (default) or `supabase`.
- `SUPABASE_URL` and `SUPABASE_SECRET_KEY`: startup stops with a clear message when the provider is `supabase` and one is missing.
- `TEST_DATABASE_URL`: optional, a local PostgreSQL database for pytest. Without it, tests use the SQLite fallback.

Settings in `default_config.yaml`, under `storage`: `retention_days: 7`, `local_copy_hours: 24`, `quota_mb: 1024`, `warn_percent: 80`, `free_percent: 90`, `max_file_mb: 50`, `cleanup_interval_minutes: 60`, `bucket: run-files`.

With the `supabase` provider, startup creates the bucket if it is missing (private, 50 MB per file). If that fails, the app still starts, and files stay `pending`.

### Database connection details

- One helper in `backend/database/db.py` builds the URL and driver options for both the app and `alembic/env.py`, which create their engines separately today.
- When `pg8000` replaces `psycopg2`, the helper removes `sslmode` from the address and passes an SSL context instead, because `pg8000` doesn't accept `sslmode`.
- PostgreSQL connections use a connect timeout of 10 seconds and `pool_recycle` of 300 seconds, because the pooler can close idle connections and a paused project would otherwise hang. `pool_pre_ping` stays on.
- SQLAlchemy's `OperationalError` with a lost or refused connection (`connection_invalidated`, or an error while connecting) and `InterfaceError` become the 503 of AC-5, beside the pool timeout that already does. Other database errors stay as they are.
- Upload threads and the hourly check use the same pool, so they count toward the limit of 10.
- The startup log line in `db.py` and the one in `migrate_to_postgres.py` print the full database address today. Log the host and database name only.

### Schema comparison

A read only script, `backend/scripts/compare_schemas.py`, reads columns, types, defaults, nullability, indexes, and constraints from two databases and prints the differences. It ignores row level security and Supabase's own schemas. Run it between a fresh local database at head and Supabase.

### Critical test scenarios

- Happy path: a run with video saves its result, files become `stored`, local copies are removed, and the video still plays with seeking, verifies **AC-7**, **AC-8**, **AC-10**, **AC-12**
- Two runs of one test case back to back keep separate files, verifies **AC-9**
- Storage is down during a run: the result is saved, files are served locally, and upload succeeds after a restart, verifies **AC-11**
- A clock moved 7 days forward: files are gone, the active baseline stays, the run page shows the message, and the PDF is rebuilt, verifies **AC-13**, **AC-14**, **AC-16**, **AC-17**
- The delete call fails halfway: rows stay, and the next check finishes, verifies **AC-13**
- Use goes above 90 percent: the oldest files go first and baselines stay, verifies **AC-15**
- A bug draft approved after expiry is still filed, verifies **AC-16**
- A run is deleted and its screenshot address is refused straight away, before any hourly check, verifies **AC-18**
- A user of another project asks for a file and gets the same refusal as today, verifies **AC-10**
- A Tester opens the storage route and gets 403, verifies **AC-19**
- pytest with a Supabase address in `.env` doesn't connect to it, verifies **AC-20**

## Build plan

Ordered as a Tracer Bullet: first the app on Supabase, then one file kind through every layer, then the rest. Tasks 1 to 4 can ship as their own pull request.

1. [x] Keep tests local: `conftest.py` sets the database, storage provider, and empty Supabase keys before settings load, and refuses a Supabase host. Add `/api/v1/settings/storage` with `provider` and `database` only. The browser test setup signs in as an admin, reads it, and stops when `database` is `supabase`. Do this before any Supabase address goes into `.env`, satisfies **AC-20**
2. [x] Connection helper for the app and Alembic, encryption for both drivers, masked log lines, 503 on lost connections, and the startup message, satisfies **AC-1**, **AC-4**, **AC-5**
3. [x] `compare_schemas.py`, the migration test for row level security, and the `run_files` migration, which also switches row level security on for `alembic_version`, satisfies **AC-2**, **AC-6**
4. [x] The backup command and the cutover in the *Migration plan*, satisfies **AC-1**, **AC-2**, **AC-3**, **AC-6**, **AC-21**
5. [x] Thin thread with screenshots only: settings, both storage versions, the bucket, the repository, capture, background upload, reading through FastAPI and Next.js, the files route, and expiry with its message on the run page, satisfies **AC-7**, **AC-8**, **AC-9**, **AC-10**, **AC-13**, **AC-16**, **AC-22**
6. [x] Videos and traces with range reads, then reports with rebuild after expiry, satisfies **AC-7**, **AC-10**, **AC-17**
7. [x] Visual images, baselines, and accessibility shots, including approve, revert, and the baseline download error, satisfies **AC-7**, **AC-14**
8. [x] Retries and the startup sweep, local copy removal, the space limit, the daily bucket check, deletion of runs and projects, bug draft references, and Jira uploads, satisfies **AC-11**, **AC-12**, **AC-15**, **AC-16**, **AC-18**
9. [x] The remaining fields of the storage route and the card in the settings Admin tab, satisfies **AC-19**
10. [x] Documents: `providers.md` (a Supabase row with a new `hosting` kind in `test_compliance_docs.py`), `data-flow.md`, `retention.md` (files move from Gaps to a limit that cites `config:storage.retention_days`, active baselines stay as a gap), `system-description.md`, `docs/api.md`, and the README, satisfies **AC-23**

## Migration plan

**Strategy**: a direct switch by setting. There are no rows to copy, and local PostgreSQL stays unchanged as the way back.

**Phases**:
1. Merge tasks 1 to 3. Nothing changes for users yet.
2. In the Supabase dashboard, turn the Data API off and copy the session pooler address.
3. With the app stopped, point `DATABASE_URL` at Supabase and run `alembic stamp b9f4e1c7d352`. The existing tables match that revision by column. Then run `alembic upgrade head`, which adds `test_cases.record_video` and `run_files`.
4. Run `compare_schemas.py`. If it reports a difference, stop and fix it in a new migration before going on.
5. Run the backup command, set the pool sizes, start the app, and sign in.
6. Compare the load time of the project list and dashboard with local PostgreSQL. Every query now crosses the internet, so a page that makes many small queries may need fixing before the team switches.
7. Merge tasks 5 to 10, then set `STORAGE_PROVIDER=supabase`.

**Rollback**: set `DATABASE_URL` back to local PostgreSQL and move the backup folder back. Work done on Supabase in the meantime stays there. For files alone, set `STORAGE_PROVIDER=local`. Files already uploaded can't be opened until it is set back.

**Risks**:
- Hidden schema differences, because the Supabase tables were made outside Alembic. Phase 4 catches these.
- Slower pages from network delay. Phase 6 measures this.
- A project paused by Supabase after about a week with little activity. The hourly check creates activity only while the backend runs.

## Consequences

**Positive**:
- Local disk stays small, and run files have a limit for the first time.
- One service decides where files live, replacing path handling spread over several modules.
- Alembic owns the Supabase schema, so later migrations work as usual.

**Negative / tradeoffs**:
- The app needs the internet, and each query is slower than on a local database.
- Visual and report evidence is gone after a week. A bug investigated later has only text.
- With 1 GB, busy weeks can delete files before 7 days.
- Cleanup runs only while the backend runs, so files can outlive 7 days during downtime.
- All existing projects, history, and users are left behind in the local database.
- The Free plan has no automatic backups.

**Neutral**:
- `vault.json` stays a local file. The database alone isn't enough to move the app to another machine.
- Old documents in RAGFlow from earlier projects stay there, with nothing in the new database pointing to them.

## Follow-up

- [ ] Development accounts with well known passwords (such as `admin@agenticai.com`) are created and reset at every start when `app_env` is `development`. Decide on this before the app is reachable from other machines.
- [ ] Set up a scheduled `pg_dump` of Supabase, or move to the Pro plan for daily backups.
- [ ] Check the server's certificate as well (`sslmode=verify-full` with the Supabase root certificate).
- [ ] Remove old RAGFlow datasets that belong to the projects left behind.
- [ ] Confirm again that run files hold only test data before testing an app with real customers.
- [ ] Add one line each for the `supabase` and `supabase-postgres-best-practices` skills to `backend/database/AGENTS.md`.

## Rationale

Reasoning and options: see [rationale.md](rationale.md).
