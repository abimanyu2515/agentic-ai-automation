# 0019. Bring the SQLite fallback schema up to the model at startup

**Date**: 2026-12-06
**Status**: Accepted

## Summary

With the JSON provider, the app keeps users, memberships and audit entries in a local SQLite file built by `create_all`. That call creates missing tables but never adds a column to a table that already exists, so an older install falls behind the model, and any code that loads a full row fails (the audit bug fixed in commit `ce3d2f2`). This spec adds a small startup step that creates missing tables, compares each existing SQLite table to the model, and adds the missing columns and indexes, keeping all data. A test keeps future columns addable, so the step never meets one it can't add.

## Requirements

**User stories**:
- As a developer on the JSON provider, I want an older `local_fallback.db` brought up to the current model when the app starts, so that features don't break or silently lose data on my existing install.
- As a developer adding a column to the model, I want a test to tell me when the startup step can't add it, so that I fix it in my change and not after someone upgrades.

**Acceptance criteria**:
- **AC-1**: On startup with the JSON provider, after `create_all`, every model column missing from an existing SQLite table is added with `ALTER TABLE ... ADD COLUMN`. Existing rows are kept, and a column with a `server_default` gets that value in existing rows.
- **AC-2**: Every model index (including partial and unique ones) missing from the live database is created. A unique index that fails because existing rows break it logs one WARNING naming the index and table, is skipped, and startup continues.
- **AC-3**: If any missing column can't be added, startup stops before `create_all` or any column or index change is made, so the file stays exactly as it was. (Another process starting at the same moment could still create tables in the short window between this check and `create_all`; that is accepted.) "Can't be added" is decided by SQLite itself: `addable_problem` runs the column's real `ALTER TABLE ... ADD COLUMN` against a throwaway in memory copy of the table holding one row, and any error (for example NOT NULL with no `server_default`, a non constant default such as `CURRENT_TIMESTAMP`, a primary key or unique column) is the problem. The error names the table, the column, SQLite's reason, and the fix ("make it nullable or give it a constant server_default").
- **AC-4**: Any other database error while adding columns rolls back every column added in that run and stops startup; the first column added is really gone from the file afterwards. The error names the table and column. A "duplicate column name" error (another process added it first) counts as done, not as an error. A locked database is waited on for up to 30 seconds before it counts as an error.
- **AC-5**: Each added column and each created index logs one INFO line on logger `backend.database.sqlite_schema_sync` (`added column projects.visual_enabled`, `created index uq_projects_owner_target_url`). When the schema already matches, the step logs nothing on that logger and changes nothing, so a second startup is a no-op.
- **AC-6**: The step runs only for the JSON provider. Inside it, `create_all` runs on any engine, but the column check and the column and index sync run only on a SQLite engine. PostgreSQL startup is unchanged (Alembic stays its only schema path).
- **AC-7**: A committed baseline, `backend/database/sqlite_schema_baseline.json`, lists every model table and its columns as of when the table was first listed. A test fails, naming the table and column, when a model column on a listed table is not in the baseline and `addable_problem` reports a problem. A second test fails, naming the table, when a model table is not in the baseline. `python -m backend.database.sqlite_schema_sync --write-baseline` adds missing tables with their current columns and never adds columns to a table already listed.
- **AC-10**: Before its first column or index change to a file, the step copies the database to `local_fallback.db.bak-<UTC timestamp>` next to it and logs the backup path at INFO. No copy is made when nothing changes.
- **AC-8**: On a database with the older `projects` shape (`OLD_PROJECTS_DDL` in `backend/tests/test_project_user_assignment.py`), after the step runs, `db.get(ProjectDB, id)` loads a full row without error.
- **AC-9**: The two existing older schema workarounds stay: the column by column placeholder insert in `backend/services/project_membership.py` and the id only project check in `backend/services/audit_service.py`. Their comments point to this spec.

## Decision

**Chosen option**: Option 1: Add missing columns and indexes at startup

The JSON provider's startup runs `prepare_sqlite_fallback(engine, Base.metadata)` in place of a bare `create_all`. It checks that every missing column can be added, creates missing tables, then runs `sync_sqlite_schema`, which backs up the file before its first change, adds missing columns in one explicit transaction and missing indexes one by one, and lets SQLite itself judge whether each column can be added. It stops startup on a column it can't add or on a database error, and a baseline lint test keeps new columns addable.

## Rationale

Reasoning and options: see [rationale.md](rationale.md).

## Feature design

**Data model sketch**: no new tables. The step changes the live SQLite schema to match `Base.metadata` (`backend/database/db_models.py`):
- adds columns that are on the model but not on the live table (today, 27 across `projects`, `executions`, `scenarios`, `test_cases`, `object_elements` on the local install);
- creates indexes that are on the model but not in the live database;
- leaves extra live columns, type differences and dropped columns alone (out of scope, see Follow-up).

New file `backend/database/sqlite_schema_baseline.json`: `{ "<table>": ["<column>", ...] }`, sorted, one entry per model table. Loaded from `Path(__file__).with_name("sqlite_schema_baseline.json")`. Once a table is listed, its entry is never regenerated; only new tables are added (AC-7).

**Module**: `backend/database/sqlite_schema_sync.py`
- `addable_problem(table, column) -> str | None`: the AC-3 rule, and the only place it lives. Refuses a primary key or unique column up front (SQLAlchemy emits those constraints at table level, so the column DDL alone would add the column without them). Otherwise builds the table's baseline shape (the model table minus this column, as a `CREATE TABLE` from each other column's `CreateColumn` DDL plus its primary key, in a fresh in memory `sqlite3` database with no indexes or foreign keys), inserts one row of default values for its NOT NULL columns, runs the real `ALTER TABLE ... ADD COLUMN <ddl>`, and returns SQLite's error message, or `None` on success. Used by the startup pre-check and by the lint test, so SQLite itself is the judge in both.
- `prepare_sqlite_fallback(engine, metadata=None) -> None`: the startup entry point. On SQLite it first runs the column check from step 1 below, so a column SQLite can't add stops startup with the file exactly as it was. On any other engine it skips that check. Then it runs `create_all`, where an `OperationalError` whose driver message contains the text `already exists` (another process created that table or index first) counts as done and `create_all` runs again at once, with no wait, up to 5 attempts in all; the tables and indexes the other process left out come from that next attempt. If the 5th attempt still fails, or the error is anything else, the plain `OperationalError` is raised unwrapped and stops startup. Then it calls `sync_sqlite_schema` (AC-3, AC-4, AC-6).
  The column check runs twice on purpose: here, so a refused column leaves the file untouched, and again as step 1 of `sync_sqlite_schema`, because that function is public and can be called on its own, and its own result (read after `create_all`) is the list the column pass adds. Do not remove either call.
- `sync_sqlite_schema(engine, metadata=None) -> None`: returns at once unless `engine.dialect.name == "sqlite"`. Reads the live tables, columns and index names with `inspect(engine)`. Column names and index names are compared without case, as SQLite does.
  1. Collects the missing columns of every existing table. If any has an `addable_problem`, raises `SchemaSyncError` listing all of them, before any change (AC-3).
  2. Right before its first change, copies the database file to `<file>.bak-<UTC timestamp>` with `sqlite3`'s backup API and logs the path; a name already taken in the same second gets a `-1`, `-2` suffix (AC-10). The source is opened with a 30 second timeout. No backup is made for an in memory database, a `file:` URI, or a path that does not exist. If the backup itself fails (disk full, a locked source past the timeout), the raw `sqlite3` error stops startup before any change.
  3. On one connection with a 30 second busy timeout (`PRAGMA busy_timeout = 30000`), sends an explicit `BEGIN IMMEDIATE` with `exec_driver_sql` (it takes the write lock up front, so the wait happens before the first change; and pysqlite never opens a transaction before DDL on its own, so without it each `ALTER` commits at once and a rollback undoes nothing), then runs `ALTER TABLE <quoted table> ADD COLUMN <ddl>` per missing column. The table name is quoted with `engine.dialect.identifier_preparer.quote`, and `<ddl>` is `CreateColumn(column)` compiled for the engine's dialect. An error whose message contains `duplicate column name` is logged at INFO as already present and skipped. Any other error sends `ROLLBACK` and raises `SchemaSyncError` naming the table and column. Otherwise `COMMIT` (AC-1, AC-4).
  4. For each model index whose name is not in the live database, runs `CREATE [UNIQUE] INDEX IF NOT EXISTS`, compiled from `CreateIndex(index, if_not_exists=True)`, in its own transaction. A unique index gets a trial run first (create, then roll back), so rows that break it cost no backup on every restart. An `IntegrityError` on a unique index whose message contains `UNIQUE constraint failed` logs a WARNING naming the index and table and is skipped. Any other error raises `SchemaSyncError` (AC-2).
  5. Logs one INFO line per change on logger `backend.database.sqlite_schema_sync` (AC-5).
- `python -m backend.database.sqlite_schema_sync --write-baseline`: adds every model table missing from the baseline, with its current columns, and leaves listed tables untouched (AC-7).

**Startup wiring**: in `on_startup` in `backend/main.py`, inside the existing `if provider == "json":` block, call `prepare_sqlite_fallback(engine, Base.metadata)` in place of `Base.metadata.create_all(engine)`. `SchemaSyncError` is not caught, so startup stops (AC-3, AC-4, AC-6). The column check must run before `create_all`: run after it, a refused column still left new tables in the file, and two processes starting together could crash in `create_all` on a table the other had just created (both found by `/check verify`).

**API surface**: none. No route changes.

**Value sourcing**:
| Action | Value produced / used | Source |
|---|---|---|
| Find missing columns | live columns per table | `inspect(engine).get_columns(table)` |
| Find missing columns | model columns per table | `Base.metadata.tables` after importing `backend.database.db_models` |
| Add a column | column DDL (type, NOT NULL, default) | `CreateColumn(column).compile(dialect=engine.dialect)` |
| Fill existing rows | value of the new column in old rows | the model column's `server_default` (none means NULL) |
| Decide addable | whether SQLite accepts the column | SQLite's answer to the real `ALTER` on an in memory copy, from `addable_problem` |
| Find missing indexes | live index names | `SELECT name FROM sqlite_master WHERE type = 'index'` |
| Tell "rows break a unique index" from other errors | error kind | `IntegrityError` on an index with `index.unique` and `UNIQUE constraint failed` in the message |
| Backup | backup file name | the live database path plus `.bak-` and the UTC time as `YYYYMMDDTHHMMSSZ` |
| Lint test | original columns per table | `backend/database/sqlite_schema_baseline.json`, loaded via `Path(__file__)` |
| Treat a lost table race as done | error kind and retry count | `OperationalError` with `already exists` in the driver message; 5 attempts, no wait, in `_create_missing_tables` |
| Run or skip the step | provider and dialect | `provider` from `backend/database/db.py` and `engine.dialect.name` |

**Key invariants**:
- The step never drops, renames or retypes a column, and never deletes a row.
- Either all missing columns of one run are added, or none are. This covers columns only: an index that then fails for a reason other than duplicate rows stops startup with the columns already committed, and the next start picks up from there.
- `addable_problem` is the only place the "can SQLite add this column" rule lives.
- Checked on SQLite 3.50: `CreateColumn` output for all 10 missing `projects` columns (for example `visual_mask_selectors JSON DEFAULT '[]' NOT NULL`, `bug_auto_submit_min_confidence FLOAT DEFAULT (0.85) NOT NULL`) adds cleanly, and an existing row gets each default.
- Checked on SQLite 3.50 with SQLAlchemy 2: inside `engine.begin()` alone, an `ALTER TABLE ADD COLUMN` survives a rollback; after an explicit `BEGIN`, `ROLLBACK` removes it. Step 3 depends on that explicit `BEGIN`.
- Indexes are matched by name only. Every index this app creates is named in the model, so a live index with the same columns under another name is not expected; if one exists, the model's index is still created beside it.
- A nullable column with only a Python side `default=` (no `server_default`) leaves existing rows NULL. Code reading such a column must accept NULL on older rows.
- Tests never run the step against `backend/database/local_fallback.db`: every test of it builds its own engine. Startup events run only inside `with TestClient(app)`, which no test uses today; a test that needs startup must point the engine at a temporary file first.
- The backup is taken after `create_all`, so it holds any new, empty tables. It still keeps every existing table and row exactly as before the step.
- Columns added by the step carry no foreign key clause. SQLite would accept a nullable `REFERENCES` column, but SQLAlchemy emits foreign keys at table level, so the clause isn't in `CreateColumn` output. The model still declares them, and PostgreSQL enforces them.

**Security model**: no new access paths. The step runs at process start with the app's own database file. Nothing user supplied reaches the DDL: table, column and index names come from the model.

**Configuration required**: none.

**Critical test scenarios**:
- Happy path: build `OLD_PROJECTS_DDL` plus a row, run the step, every model column exists, the old row is kept with server defaults filled, and `db.get(ProjectDB, id)` works, verifies **AC-1**, **AC-8**
- Indexes: a live `projects` table missing `uq_projects_owner_target_url`, the step creates it; with two rows breaking it, a WARNING and startup continues, verifies **AC-2**
- Unsafe column: a test model table with an added NOT NULL column without server default, the step raises naming it and the live schema is unchanged; a `server_default` of `'(x)'` or `'CURRENT_x'` inside a quoted string literal is accepted, verifies **AC-3**
- Failure: force a non duplicate error on the second `ALTER` on a file database, then reopen the file: the first column is gone and `SchemaSyncError` names the second, verifies **AC-4**
- Race: a column added by another connection between inspect and alter, treated as done; a second connection holding a write lock for 1 second is waited on, not an error, verifies **AC-4**
- Idempotent: a second run logs nothing on the named logger (`caplog` at INFO), changes nothing and makes no backup, verifies **AC-5**, **AC-10**
- PostgreSQL: a non SQLite engine returns without inspecting, verifies **AC-6**
- Lint: the real model passes against the committed baseline; a fake extra NOT NULL column fails with its name; a fake new model table missing from the baseline fails with its name; `--write-baseline` adds that table and leaves the others byte for byte, verifies **AC-7**
- Backup: a run that adds a column leaves a `.bak-` copy whose `projects` table still has the old columns, verifies **AC-10**
- Startup order: through `prepare_sqlite_fallback`, a refused column with a new model table pending leaves the file byte for byte unchanged, verifies **AC-3**
- Table race: another connection creates a table between `create_all`'s check and its `CREATE TABLE`; startup still completes and the table's indexes exist (created by `create_all`'s next attempt), verifies **AC-4**

## Build plan

Tracer Bullet: the first slice carries one real column from model to the live file through startup, then the slices thicken it.

1. `sqlite_schema_sync.py` with `addable_problem` (the in memory trial), `prepare_sqlite_fallback` (the column check before `create_all`, and the `already exists` retry), the backup, the column pass (busy timeout, explicit `BEGIN`, duplicate column handling, `ROLLBACK` and `SchemaSyncError`) and INFO logging; call it from `on_startup`; add `*.db.bak-*` to `.gitignore`; tests for the happy path, the unsafe column, the rollback on a file database, the race and lock wait, the second run, the backup the PostgreSQL skip, the startup order and the table race, satisfies **AC-1**, **AC-3**, **AC-4**, **AC-5**, **AC-6**, **AC-8**, **AC-10**
2. The index pass (`IF NOT EXISTS`, the unique index WARNING and skip); tests for both cases, satisfies **AC-2**, **AC-5**
3. `--write-baseline` (adds new tables only), the committed `sqlite_schema_baseline.json`, and both lint tests in `backend/tests/test_sqlite_schema_sync.py`, satisfies **AC-7**
4. Point the comments in `project_membership.py` and `audit_service.py` at spec 0019, satisfies **AC-9**
5. Start the app on a copy of an older `local_fallback.db` and check the log and the schema (see [verify.md](verify.md)), satisfies **AC-1**, **AC-2**, **AC-5**

## Migration plan

**Strategy**: no separate migration. The startup step is the migration for SQLite, and Alembic stays the migration path for PostgreSQL.
**Phases**:
1. Ship the step. The first startup on each install adds the missing columns and indexes, and later startups do nothing.
**Rollback**: revert the commit. Columns the step already added stay in the file, and older code ignores them, so nothing breaks. To return a file to its exact earlier shape, restore its `.bak-` copy.
**Risks**: a unique index that existing rows break is skipped, so that rule stays unenforced on that install until the rows are fixed (the WARNING says so).

## Consequences

**Positive**:
- Older installs stop failing on full row reads, and this class of silent data loss (the audit bug) ends for columns.
- A developer learns about a column SQLite can't add from a failing test in their own change.
- No new tooling: SQLAlchemy's inspector and DDL compiler only.

**Negative / tradeoffs**:
- Two schema paths now exist: Alembic for PostgreSQL, this step for SQLite. A change Alembic can express but this step can't (a rename, a type change, a dropped column) silently stays different on SQLite.
- A new column on an existing table must be nullable or have a constant `server_default`. This is the safe pattern for PostgreSQL too, but it is now enforced.
- Added foreign key columns are not enforced on older SQLite files.
- Startup can now stop on a schema problem, where before it came up and failed later.
- The baseline file grows with each new table, and stale entries for removed columns are harmless but remain.
- Each upgrade leaves a `.bak-` copy of the database beside it. They are ignored by git but are not cleaned up automatically.
- `addable_problem` builds a scratch in memory table per missing column, which costs a few milliseconds per column at startup and in the lint test.

**Neutral**:
- `alembic/env.py` still points SQLite at `local_fallback.db`, but nobody runs Alembic there. This spec does not change that.

## Follow-up

- [x] `backend/database/AGENTS.md` should say that a new column on an existing table must be nullable or have a constant `server_default`, and that the SQLite fallback is synced at startup by `sqlite_schema_sync.py` (for `/sync`)
- [ ] Decide later whether type changes, renames and dropped columns on SQLite need handling, or a "reset the fallback database" command is enough
- [ ] Consider wrapping the final failure of the `create_all` retry in `SchemaSyncError` with a clearer message (from the spec 0019 cross check); today the plain `OperationalError` stops startup
