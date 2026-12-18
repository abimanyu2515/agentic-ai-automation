# 0026. Rationale: Supabase database and run file storage

The build spec is [index.md](index.md). This file records why.

## Context

> ⚠️ Premise note: this covers two changes, the database move and the file storage. They share one provider, one set of secrets, and one cutover, so they stay in one spec. The build plan lets the database ship first on its own.

The app stores its data in a PostgreSQL database on one machine, and every run file in folders beside the code. Nothing deletes those files. On 2026-12-17 they came to about 1.4 GB. Spec 0018 already lists run artifacts and reports as stores with no limit.

Files are written by two runners (Python and Next.js) and read by many parts of the app: file routes in both servers, reports, Jira uploads, bug drafts, visual comparison, and self healing. Most of them use a saved local path. Any change of location has to reach all of them.

The Supabase project is on the Free plan, which sets hard limits: 1 GB of storage, 50 MB per file, 60 database connections, and a pause after about a week with little activity. The backend is a single long running server on a developer's machine, reached only from that machine.

The automated tests use whichever database the app is set to use. That was acceptable with a local database and isn't with a shared hosted one.

## Options considered

### Option 1: Keep the app's data layer, add a small file service

SQLAlchemy and Alembic stay and point at Supabase. One new service and one table handle files, and a worker in the backend handles uploads and cleanup.

**Pros**:
- No change to repositories, permissions, or login.
- Reuses the worker patterns and the `httpx` package already in the project.
- Works on local disk too, so tests and offline work need no account.

**Cons**:
- Cleanup depends on the backend running.
- Files pass through the backend, which uses its bandwidth.

### Option 2: Let Supabase run more of it

Cleanup runs as a Supabase scheduled function (`pg_cron` with an Edge Function), and the browser loads files through short lived signed links.

**Pros**:
- Cleanup runs even when the backend is off.
- Less traffic through the backend.

**Cons**:
- Adds a second language, a second deployment, and two database extensions.
- A signed link works for anyone who has it, and HTML reports lose the header that blocks their scripts.
- Can't be tested without a Supabase environment.

### Option 3: Move only the database, clean local files

The database moves. Run files stay on local disk with a 7 day cleanup.

**Pros**:
- Much less code, and no storage quota to manage.
- Full use of local disk speed.

**Cons**:
- Files remain tied to one machine, which is the reason for moving them.
- A database on one side and files on the other means a second machine shows runs with no evidence.

## Rationale

Option 1 fits a small team with one long running server. The database part is close to a settings change because the app already speaks PostgreSQL. Files need real work in any option, because so many readers use local paths, and one service in front of them is the smallest change that covers them all. Option 2's main benefit, cleanup while the backend is off, matters little here: no new files appear while it is off, and the first check after startup catches up. Option 3 was the cheapest, but the engineer wants all run files in Supabase.

**Choices inside the option**

| Choice | Pick | Why | Runner up |
|---|---|---|---|
| Connection | Session pooler, port 5432 | Works on networks without IPv6 and behaves like a normal connection. | Direct connection, which needs IPv6 on the Free plan |
| Pool size | 5 plus 5 overflow | 15 of 60 connections were already in use by Supabase itself. Spec 0022 limits each request to one connection, so 10 is enough for a small team | 10 plus 20, today's size, which could use half the limit |
| Storage client | `httpx` | Four calls are needed, and the package is already installed | The official `supabase` package |
| Tracking | A `run_files` table | Tells an expired file from one never captured, and gives totals without listing the bucket | Listing the bucket |
| Copy at the end of a run | Copy first, then upload | The Python runner overwrites a test case's folder on its next run, so a background upload could lose files or send the wrong ones | Upload before the run ends, which makes every run wait |
| Object names | The row id | Storage restricts characters in names, and test names can hold anything | Cleaned up file names |
| Schema setup | Stamp, then upgrade | Nothing is dropped, and row level security stays on | Drop and rebuild |
| Repository | One SQLAlchemy version | The JSON provider already has a SQLite database for this, so a separate JSON store adds only code | A JSON store beside it |
| Live preview frames | Not uploaded | They were 184 MB of 313 MB of screenshots and only serve the live view | Upload everything |

**Why baselines are an exception.** A baseline is the approved picture of a page. If it expired, the next run would adopt whatever it saw as the new baseline, and a real visual bug could pass unnoticed.

**Why 24 hours of local copies.** Failure analysis, self healing, report building, and Jira uploads read files shortly after a run. A day lets them finish without a download. Anything later, such as a bug draft approved two days on, goes through the file service.

## Evidence

### Supabase project on 2026-12-17 (read only checks)

- PostgreSQL 17.12, `max_connections` 60, 15 connections open before the app connects.
- 35 app tables in `public`, all empty, all with row level security on and no policies. The `anon` and `authenticated` roles hold full table rights, so row level security is the only barrier while the Data API is on.
- One migration is recorded by Supabase (`initial_app_schema`). There is no `alembic_version` table.
- Compared with the models by column name, the only difference is the missing `test_cases.record_video`, added by revision `c5d8f2a1b746`. That is why the stamp uses the revision before it, `b9f4e1c7d352`. Types, constraints, and index definitions were not compared, which is the job of `compare_schemas.py`.
- No storage buckets.

### Local files on 2026-12-17

| Folder | Size | Main content |
|---|---|---|
| `frontend/artifacts/` | 100 MB | Run folders per test case |
| `frontend/public/artifacts/` | 462 MB | Screenshots 313 MB, traces 135 MB, video 8.5 MB |
| `data/` | 917 MB | PDF reports 781 MB, HTML reports 95 MB |

Run folder files dated in the last 7 days came to about 545 MB. Some dates may come from files being moved, so treat this as an upper guess for one week. After leaving out live frames, a normal week should fit in 1 GB, but not with much room.
