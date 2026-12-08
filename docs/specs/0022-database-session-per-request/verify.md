# Verify: one database session per request · spec 0022 · updated 2026-12-08 (verified 2026-12-08)
_Steps derived from spec 0022 acceptance criteria. `/check verify` runs these; `/test` locks the durable ones._

## UI / manual
- [x] Start the backend on PostgreSQL (`uvicorn backend.main:app --port 8000`), open the app, sign in, and reload the project page several times quickly → every panel loads, no request hangs, and the server log has no `QueuePool limit` line → AC-1
- [x] While the page is open, run `SELECT state, count(*) FROM pg_stat_activity WHERE datname = current_database() GROUP BY state;` → no `idle in transaction` sessions stay behind once the page settles → AC-1, AC-3
- [ ] Start a batch run, open its live stream, and while it streams load the project list in another tab → the list answers 200 and the stream keeps going → AC-6
- [x] Send a chat message (with `CHAT_ENABLED=true`) and, while the reply streams, load the project page → the page answers 200 → AC-6
- [x] Overload is easiest to see in the test `test_an_exhausted_pool_answers_503`, which holds the only connection of a one connection pool and calls `GET /api/v1/projects/{id}` → `503`, header `Retry-After: 5`, body `{"detail": "The server is busy, try again shortly"}`, and one `Database pool exhausted:` warning → AC-8
- [x] Repeat the page reload check with `REPOSITORY_PROVIDER=json` (login data on the SQLite fallback) → same result → AC-9

## Commands
- [x] `pytest -q backend/tests/test_request_session.py` → 11 passed → AC-1 to AC-10
- [x] `pytest -q` → the whole suite passes (2084 on 2026-12-08) → AC-2, AC-4
- [x] Start a backend, then `cd backend && OBJREPO_BASE_URL=http://127.0.0.1:8000 npx playwright test e2e/object-repository.spec.ts e2e/script-healing.spec.ts --project=chromium` three times in a row → 9 passed each run → AC-10
- [x] `grep -rn "SessionLocal()" backend --include=*.py` outside `backend/database/`, `backend/scripts/`, Alembic and the `migrate_*` scripts → no match → AC-2

## Value sourcing
- [x] The session to use: inside a request a store write and the next repository read see the same `Session` (`test_a_sync_dependency_and_the_route_share_one_session`); outside a request each call gets its own (`test_outside_a_request_each_outermost_call_gets_its_own_short_session`) → AC-2, AC-3
- [x] Session lifetime: a `BackgroundTasks` job sees no checked out connection (`test_the_session_ends_before_background_tasks_run`); a stream route frees it before streaming (`test_an_open_stream_holds_no_connection`) → AC-6, AC-7
- [x] Stream values: the help chat stream gets `user_id` copied before the session ends; a stream body that touches the request's `user` would raise `DetachedInstanceError` → AC-6
- [x] `Retry-After` is the constant `5` → AC-8
- [x] The 503 log line shows `engine.pool.status()` with `Checked out connections: 1` on the one connection pool → AC-8
- [x] The tiny pool test uses its own engine: `pool_size=1`, `max_overflow=0`, `pool_timeout=3` → AC-10

## Acceptance-criteria coverage
- AC-1: concurrent reads on a one connection pool, pg_stat_activity check · AC-2: shared session tests, grep · AC-3: short sessions outside a request · AC-4: commit then read in one request · AC-5: `test_a_database_error_rolls_back_and_the_request_goes_on` · AC-6: stream tests and manual stream checks · AC-7: background task and thread test · AC-8: 503 test and manual pool check · AC-9: JSON provider pool test and manual check · AC-10: pool test (fails on the old design with 503s, checked 2026-12-08) and three e2e runs
