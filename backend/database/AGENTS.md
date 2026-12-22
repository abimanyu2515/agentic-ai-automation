# Database

## Overview

This area owns SQLAlchemy engine setup, ORM models, sessions, and Alembic migrations. The application can use the JSON repository while database dependent features use the SQLAlchemy database.

## Key files

| File | Owns |
|---|---|
| `backend/database/db.py` | Engine creation and session lifecycle |
| `backend/database/request_session.py` | One session per API request (spec 0022): `RequestSessionMiddleware`, `data_session()`, `current_session()`, `end_request_session()`, `detach_request_session()`, the pool timeout check |
| `backend/database/db_models.py` | SQLAlchemy table mappings |
| `backend/database/alembic/` | Schema migration history |
| `backend/database/alembic/versions/f4c2d8e6a915_add_test_case_script_heals.py` | Script healing table and the one pending suggestion constraint |
| `backend/database/sqlite_schema_sync.py` | Startup sync of the SQLite fallback: creates tables, adds missing columns and indexes (spec 0019) |
| `backend/database/sqlite_schema_baseline.json` | Columns of each model table when it was first listed, read by the addable column lint test |
| `backend/scripts/compare_schemas.py` | Read only schema diff of `DATABASE_URL` against `SCHEMA_REFERENCE_URL` (spec 0026) |

## Conventions

* The JSON provider uses a local SQLite fallback for database dependencies.
* PostgreSQL uses the configured pool settings and connection health checks.
* Get every session from `data_session()` (repositories, stores, services) or `get_db` (route dependencies). Inside a request both give the one request session; outside a request `data_session()` opens a short one and closes it when the outermost call returns (spec 0022). Never open `SessionLocal()` or `get_db_session()` in a request path: a second session per request deadlocks the pool. `test_request_session.py` fails on a new `SessionLocal()` call outside `backend/database/`, `backend/scripts/`, `backend/tests/` and the `migrate_*` scripts.
* Roll back immediately after every database exception, then close or remove the session before reuse.
* The request session is the exception: roll it back but never close it. Only `RequestSessionMiddleware` and `end_request_session()` close it.
* A dependency that queries the database is a plain `def`, never `async def`. An async one waits for a pooled connection on the event loop, and with the pool empty no request can finish to free one.
* A pool timeout before the response starts answers 503 with `Retry-After: 5` and logs `Database pool exhausted:` with the pool status (spec 0022, AC-8). Treat that log line as overload, not a bug.
* Add schema changes through a new Alembic migration. Project URL normalization belongs in the shared project configuration service.
* Script heal persistence uses `test_case_script_heals` in PostgreSQL or `backend/database/script_heal_store.json` in the JSON provider.
* Alembic never runs on the SQLite fallback. With the JSON provider, startup calls `prepare_sqlite_fallback()`, which adds missing columns and indexes to an older `local_fallback.db` after a `.bak-<UTC stamp>` backup. It only adds; it never renames, retypes, or drops.
* A new column on an existing table must be nullable, have a constant `server_default`, or have a constant Python `default` (a scalar, `dict` or `list`), which the sync turns into a SQLite DEFAULT. Otherwise `backend/tests/test_sqlite_schema_sync.py` fails, and startup on an older SQLite file stops with `SchemaSyncError`.
* A uniqueness rule on an existing table is a named unique `Index` in `__table_args__`, not a `UniqueConstraint`, so the SQLite sync can add it to an older file. The sync skips it with a warning when existing rows break it; the Alembic migration removes duplicates before creating it (see `c3a9e7d15b20` for `project_users`).
* After adding a model table, run `python -m backend.database.sqlite_schema_sync --write-baseline`. It lists only new tables and never changes a listed one.
* The app's database is Supabase PostgreSQL (spec 0026), reached through `DATABASE_URL` from `.env`. `database_connection()` in `db.py` adds `sslmode=require` to a Supabase URL. Supabase's free plan allows few connections: keep `DB_POOL_SIZE=5` and `DB_MAX_OVERFLOW=5`, or startup logs a warning.
* Before a schema change, a migration, or a slow query, load the `supabase-postgres-best-practices` skill. For Supabase connection, Storage, or log problems, load the `supabase` skill.

## Gotchas

* `alembic upgrade head` can't build an empty database: an old migration expects `scenarios.rejected`, which no migration adds. Build one with `python create_fresh_db.py` instead, then check it with `python -m backend.scripts.compare_schemas`.
* A PostgreSQL transaction stays failed after one query or flush error until rollback. Later queries can raise `InFailedSqlTransaction`.
* Windows Smart App Control can block psycopg2's DLL. `resolve_postgres_driver()` in `db.py` then switches the URL to the pure Python `pg8000` driver, which must be installed.
* `users`, `auth_sessions`, `auth_accounts`, and `auth_verifications` are also written by Better Auth from Next.js (spec 0027). Their timestamps use `AuthDateTime`: `timestamptz` on PostgreSQL, ISO text on SQLite, because Better Auth's SQLite adapter writes strings. Keep their column names in step with `frontend/lib/auth/server.ts`.
* `users.approval_status` defaults to `pending` in PostgreSQL (what a Better Auth sign up gets) and to `approved` in Python (seeded and test users).
* The execution table stores the immutable project configuration snapshot without passwords.
* The JSON stores (`project_store.json`, `vault.json`, and others) live at fixed paths beside the code, not the working directory. Starting the app from another folder still writes to them, and startup runs one time store migrations.

_Drafted by /audit from the repo, worth a quick human pass. Edit freely: once a line stops matching this draft, later runs treat it as curated and will flag rather than overwrite it._
