# Database

## Overview

This area owns SQLAlchemy engine setup, ORM models, sessions, and Alembic migrations. The application can use the JSON repository while database dependent features use the SQLAlchemy database.

## Key files

| File | Owns |
|---|---|
| `backend/database/db.py` | Engine creation and session lifecycle |
| `backend/database/db_models.py` | SQLAlchemy table mappings |
| `backend/database/alembic/` | Schema migration history |
| `backend/database/alembic/versions/f4c2d8e6a915_add_test_case_script_heals.py` | Script healing table and the one pending suggestion constraint |
| `backend/database/sqlite_schema_sync.py` | Startup sync of the SQLite fallback: creates tables, adds missing columns and indexes (spec 0019) |
| `backend/database/sqlite_schema_baseline.json` | Columns of each model table when it was first listed, read by the addable column lint test |

## Conventions

* The JSON provider uses a local SQLite fallback for database dependencies.
* PostgreSQL uses the configured pool settings and connection health checks.
* Use `get_db_session()` when a short lived direct database session is needed.
* Roll back immediately after every database exception, then close or remove the session before reuse.
* Add schema changes through a new Alembic migration. Project URL normalization belongs in the shared project configuration service.
* Script heal persistence uses `test_case_script_heals` in PostgreSQL or `backend/database/script_heal_store.json` in the JSON provider.
* Alembic never runs on the SQLite fallback. With the JSON provider, startup calls `prepare_sqlite_fallback()`, which adds missing columns and indexes to an older `local_fallback.db` after a `.bak-<UTC stamp>` backup. It only adds; it never renames, retypes, or drops.
* A new column on an existing table must be nullable, have a constant `server_default`, or have a constant Python `default` (a scalar, `dict` or `list`), which the sync turns into a SQLite DEFAULT. Otherwise `backend/tests/test_sqlite_schema_sync.py` fails, and startup on an older SQLite file stops with `SchemaSyncError`.
* A uniqueness rule on an existing table is a named unique `Index` in `__table_args__`, not a `UniqueConstraint`, so the SQLite sync can add it to an older file. The sync skips it with a warning when existing rows break it; the Alembic migration removes duplicates before creating it (see `c3a9e7d15b20` for `project_users`).
* After adding a model table, run `python -m backend.database.sqlite_schema_sync --write-baseline`. It lists only new tables and never changes a listed one.

## Gotchas

* A PostgreSQL transaction stays failed after one query or flush error until rollback. Later queries can raise `InFailedSqlTransaction`.
* Windows Smart App Control can block psycopg2's DLL. `resolve_postgres_driver()` in `db.py` then switches the URL to the pure Python `pg8000` driver, which must be installed.
* The execution table stores the immutable project configuration snapshot without passwords.
* The JSON stores (`project_store.json`, `vault.json`, and others) live at fixed paths beside the code, not the working directory. Starting the app from another folder still writes to them, and startup runs one time store migrations.

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching this draft, later runs treat it as curated and will flag rather than overwrite it._
