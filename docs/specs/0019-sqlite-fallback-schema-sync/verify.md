# Verify: SQLite fallback schema sync · spec 0019
_Steps derived from spec 0019 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

_Work on a copy of the database. Back up `backend/database/local_fallback.db` before starting the app against it._

## Manual
- [x] Copy an older `local_fallback.db` (the current local one has 18 `projects` columns), start the app with the JSON provider → one INFO `added column ...` line per missing column, and `PRAGMA table_info(projects)` lists every model column → AC-1, AC-5
- [x] Count rows in `users`, `projects` and `audit_logs` before and after → unchanged; new columns with a server default hold it in old rows → AC-1
- [x] Check `sqlite_master` for the model's indexes, for example `uq_projects_owner_target_url` → present, each with one INFO line → AC-2, AC-5
- [x] Insert two projects that break a unique index on an older copy, start the app → one WARNING naming the index, and the app still starts → AC-2
- [x] After that first start, a `local_fallback.db.bak-<timestamp>` file sits beside the database, its `projects` table still has the old columns, `git status` doesn't list it, and the log names its path → AC-10
- [x] Start the app again → no sync log lines, no schema change, no new backup → AC-5, AC-10
- [x] Start two processes on the same older copy at the same moment → both come up, and each column appears once → AC-4
- [x] Add a NOT NULL column with no server default to a model on a scratch branch, start the app → startup stops with an error naming the table, column and fix, and the file is unchanged → AC-3
- [x] Start with `REPOSITORY_PROVIDER=postgres` → no sync log lines; Alembic stays the only schema path → AC-6
- [x] On the synced copy, add a user to a JSON project and update the project → the membership saves and the `audit_logs` entry is written → AC-8, AC-9

## Tests
- [x] `pytest -q backend/tests/test_sqlite_schema_sync.py` passes, including the lint test against the committed baseline → AC-7
- [x] `python -m backend.database.sqlite_schema_sync --write-baseline` on a clean checkout → `git diff` shows no change → AC-7
- [x] Add a column to a listed table, run `--write-baseline` → the baseline is unchanged, and the lint test still checks the new column → AC-7

## Value sourcing
- [x] Column DDL comes from `CreateColumn` for the SQLite dialect: a JSON column's `server_default` `'[]'` appears in the `ALTER` → AC-1
- [x] The lint test and the startup step call the same `addable_problem`, and it runs a real `ALTER` on an in memory copy → AC-3, AC-7
- [x] The column pass sends `BEGIN` before the first `ALTER` (log SQL with `echo=True` on a scratch engine) → AC-4
