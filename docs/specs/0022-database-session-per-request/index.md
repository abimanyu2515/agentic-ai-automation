# 0022. Use one database session per request

**Date**: 2026-12-08
**Status**: Accepted

## Summary

Today one API request can need two database connections at the same time: one for the login and permission checks, and one for the repository that reads the project data. When many requests arrive together (the browser startup sends dozens), every connection in the pool belongs to a request that is waiting for its second one, and the server hangs until a 30 second timeout fails them with 500. This spec gives each request a single shared database session (one connection at most), keeps short sessions for work outside a request, ends the session before long streams start, and turns a real overload into a clear 503. Nothing changes in the database schema, the API shape, or permissions.

## Requirements

**User stories**:
- As a tester, I want the app to load and the API to answer when many requests arrive at once, so that pages and browser tests don't hang at startup.
- As an operator, I want a real overload to show as a 503 with a pool status log, so that I can tell overload apart from a bug.

**Acceptance criteria**:
- **AC-1 (one connection per request)**: a request that passes the login and permission checks and then calls the project repository and any store holds at most one pooled connection at any moment.
- **AC-2 (one shared session)**: inside a request, `get_db`, `PostgresProjectRepository`, and every module that today opens `SessionLocal()` (the 16 listed under Session sources) use the same request session.
- **AC-3 (outside a request)**: with no active request session (background workers, agents, scripts, threads, streams), each outermost repository or store call opens its own session and closes it when it returns. No connection stays idle in transaction between calls.
- **AC-4 (commits per call)**: repository and store methods keep committing at the end of each call, as today. Inside a request they commit the shared session but never close it; the commit hands the connection back to the pool until the next query.
- **AC-5 (database errors)**: when a SQLAlchemy error happens inside a request, the request session is rolled back before anything else uses it, and the error reaches the route as it does today. Uncommitted work from earlier in the request is discarded.
- **AC-6 (streams)**: each streaming route (`StreamingResponse`, 6 today in `backend/main.py`) finishes its login and permission checks, copies the plain values it needs (ids, email, role) out of ORM objects, and ends the request session (commit, then close) before returning the response. The stream body then gets short sessions per call (AC-3), so an open stream holds no connection between calls.
- **AC-7 (never inherit)**: work started from a request through `run_in_context`, a `ThreadPoolExecutor` job, a `threading.Thread`, or FastAPI `BackgroundTasks` never uses the request session; it gets short sessions per call (AC-3).
- **AC-8 (overload answer)**: when a connection can't be had within `pool_timeout` before the response has started, the API answers `503` with `Retry-After: 5` and the body `{"detail": "The server is busy, try again shortly"}`, and logs one warning with the pool status (size, checked out, overflow). It never answers 500 for this. A timeout inside a stream after the first byte is only logged, with the same warning.
- **AC-9 (both providers)**: the behavior is the same on PostgreSQL and on the SQLite fallback the JSON provider uses for login data.
- **AC-10 (regression proof)**: a pytest test runs the real app on a one connection pool (`pool_size=1`, `max_overflow=0`, short `pool_timeout`) with `PostgresProjectRepository` on a SQLite file, and concurrent requests to project routes (a list read, a project read, and an object repository store read) all answer 200. The same test fails on the old design. The two e2e specs `object-repository.spec.ts` and `script-healing.spec.ts` pass three runs in a row against a running backend.

## Decision

**Chosen option**: Option 1: one session per request, held in a context variable.

A request opens one `Session` at the start; `get_db`, the project repository, and every store use it through a single accessor; code with no active request session falls back to a short session per outermost call.

## Feature design

**Session sources** (all move to the accessor):
- `get_db` in `backend/dependencies/auth_dependencies.py` (login, permissions, audit, memberships).
- `PostgresProjectRepository.session` (today a thread local `scoped_session`).
- The 16 modules that call `SessionLocal()` today: `backend/main.py` (3 sites), `postgres_accessibility_repository.py`, `postgres_bug_report_repository.py`, `postgres_chat_repository.py`, `postgres_object_repository_store.py` (2 sites), `postgres_token_usage_store.py` (2 sites), `postgres_visual_repository.py`, and the services `accessibility_scan_service.py`, `approval_service.py`, `object_repository_healing.py`, `object_repository_scan.py`, `script_repair_service.py`, `visual_regression_service.py`, `visual_scan_service.py`. Scripts and Alembic (`backend/scripts/`, `migrate_*.py`, `alembic/env.py`) are out of scope.

**New module** `backend/database/request_session.py` owns the request session:
- `_request_session: ContextVar[RequestSession | None]`, where `RequestSession` is a lazy holder: an optional `Session`, an `active` flag, and a lock for the first open.
- `RequestSessionMiddleware`: a pure ASGI middleware (not `BaseHTTPMiddleware`) added in `backend/main.py`. For each `http` request it sets the variable to a new holder before calling the app, and when the response finishes it rolls back any open transaction, closes the session if one was opened, sets `active = False`, and resets the variable. Every thread that runs with the request's context (FastAPI runs sync dependencies and sync routes on worker threads with a copy of it) sees the same holder object, so a session opened in a dependency is the one the route and the repository use. A `ContextVar.set()` inside a sync dependency would stay in that thread's copy, which is why the holder is set by the middleware.
- `request_session_scope()`: the dependency behind `get_db`. It yields the holder's session, opening it on first use; it does not close it (the middleware does).
- `current_session() -> Session | None`: the holder's session while the holder is `active` (opening it on first use), else `None`. Requests that never touch the database (static files) never open one.
- `data_session()`: a context manager for repositories and stores. Inside an active request it yields the request session and never closes it. Otherwise it yields a fresh `SessionLocal()` and closes it on exit (nested `data_session()` calls in one call chain reuse the outer one).
- `end_request_session()`: commit, close, `active = False`. Used by streaming routes before they return (AC-6).
- `detach_request_session(fn)`: wraps a callable so it runs with the variable set to `None`. `run_in_context` in `backend/services/llm_context.py` applies it (AC-7). FastAPI `BackgroundTasks` run after the response, when the holder is no longer `active`, so they fall back to short sessions without extra code.

**Repository**: `PostgresProjectRepository.session` returns `current_session()` when there is one, else the existing thread local `scoped_session` with its release after the outermost call (the 2026-12-08 fix stays for this path). `_flush_or_commit`, `commit`, and `rollback` call `db_session.remove()` only on the fallback path, never on the request session. The explicit transaction flag moves from the shared repository object (`self._in_explicit_transaction`, today read by every thread) to `session.info["explicit_transaction"]`.

**Errors (AC-5)**: `_rollback_on_database_errors` rolls back whichever session the call used. On the request session it rolls back and keeps it open (the route may still write a refusal log); on the fallback it rolls back and removes, as today.

**Overload (AC-8)**: an exception handler in `backend/main.py` for `sqlalchemy.exc.TimeoutError` returns the 503 and logs `Database pool exhausted: <engine.pool.status()>` once per occurrence.

**Value sourcing**:
| Action | Value produced / displayed | Source |
|---|---|---|
| Any repository or store call | the session to use | `current_session()` when a request session is active, else a fresh `SessionLocal()` (AC-3) |
| Request session lifetime | when it opens and closes | opened on first use through the holder `RequestSessionMiddleware` set; closed when the response finishes, or earlier by `end_request_session()` for streams |
| Stream body | user id, email, role it needs | plain values copied in the route before `end_request_session()` (AC-6) |
| 503 answer | `Retry-After` | the constant `5` seconds |
| 503 log line | pool status | `engine.pool.status()` |
| Tiny pool test | pool size and timeout | the test's own engine: `pool_size=1`, `max_overflow=0`, `pool_timeout=3` |

**Key invariants**:
- A request never opens a second session from the pool while its request session is active.
- Only `RequestSessionMiddleware` and `end_request_session()` close the request session.
- A thread or stream never touches an ORM object loaded by the request session after the request session ends.
- `get_current_user` stays a plain `def` (an `async def` dependency that queries blocks the event loop while it waits for a connection).

**Security model**: unchanged. Login, permission, and project access checks run as today on the request session.

**Configuration required**: none. `repository.pool_size` (10), `max_overflow` (20), and `pool_timeout` (30) keep their values and env overrides.

**Critical test scenarios**:
- One connection pool: concurrent project list, project read, and object repository page reads all answer 200; verifies **AC-1**, **AC-2**, **AC-10**.
- The same request uses one session: a route that audits and calls the repository sees the same `Session` object in both; verifies **AC-2**.
- Outside a request: after a repository read on a worker thread, no session is registered on that thread; verifies **AC-3**.
- A store write inside a request commits and the next read in the same request still works; verifies **AC-4**.
- A forced `SQLAlchemyError` in a repository call inside a request: the session is rolled back, the route answers as today, and a later query in the request succeeds; verifies **AC-5**.
- A streaming route on a one connection pool: while the stream is open, another request answers 200; verifies **AC-6**.
- A job submitted with `run_in_context` from a request, and a `BackgroundTasks` function, both see `current_session()` as `None`; verifies **AC-7**.
- A sync dependency opens the session and the sync route body gets the same `Session` object from `current_session()`; verifies **AC-2**.
- Pool exhausted (hold the only connection, then request): 503 with `Retry-After: 5` and one warning log; verifies **AC-8**.
- The one connection pool test runs with the JSON provider settings too; verifies **AC-9**.

## Build plan

Tracer Bullet: one request carries a single session through auth, the repository, and the overload answer first, then every store moves onto it.

1. Add `backend/database/request_session.py` (the lazy holder, `RequestSessionMiddleware`, `request_session_scope`, `current_session`, `data_session`, `end_request_session`, `detach_request_session`), register the middleware in `backend/main.py`, and make `get_db` delegate to `request_session_scope`, satisfies **AC-2**, **AC-9**.
2. Point `PostgresProjectRepository.session` at `current_session()` with the fallback, limit `db_session.remove()` to the fallback, move the explicit transaction flag into `session.info`, and keep the error rollback rules, satisfies **AC-1**, **AC-3**, **AC-4**, **AC-5**.
3. Add the `sqlalchemy.exc.TimeoutError` handler (503, `Retry-After: 5`, one warning with pool status), satisfies **AC-8**.
4. Make `run_in_context` run its callable through `detach_request_session`, and in each of the 6 streaming routes copy the plain values the stream needs and call `end_request_session()` before returning, satisfies **AC-6**, **AC-7**.
5. Add the one connection pool test (project list and project read) and the scenarios for AC-3, AC-5, AC-6, AC-7, AC-8, satisfies **AC-1**, **AC-3**, **AC-5**, **AC-6**, **AC-7**, **AC-8**, **AC-10**.
6. Move the 16 `SessionLocal()` sites onto `data_session()`, keeping each one's commit, and remove their own `close()` of the request session, satisfies **AC-2**, **AC-4**.
7. Extend the one connection pool test with an object repository store read and an audit writing route, and run it with the JSON provider settings, satisfies **AC-2**, **AC-9**, **AC-10**.
8. Run the full pytest suite and the two e2e specs three times in a row against a running backend; document the 503 in `docs/api.md`, satisfies **AC-8**, **AC-10**.

## Consequences

**Positive**:
- A request can no longer deadlock the pool, and the pool size again means "concurrent requests", not half of that.
- Overload shows as a 503 with a pool status log instead of a hang and a 500.

**Negative / tradeoffs**:
- Repository commits now also commit whatever the route added earlier to the shared session (for example an audit row). Writes that relied on being separate transactions become one sequence; a failure rolls back the whole request's uncommitted work (AC-5).
- Per call commits expire ORM objects in the shared session, so reading `user` after a repository write reloads it (one extra query).
- Streaming routes must copy plain values before `end_request_session()`; touching a request ORM object in a stream body raises `DetachedInstanceError`.
- Every new module that needs a session must use `data_session()`; a fresh `SessionLocal()` in a request path brings the deadlock back.

**Neutral**:
- No schema change and no migration. No API shape change apart from the new 503.
- The 2026-12-08 `/debug` fixes stay: the outermost call release becomes the fallback path, and `get_current_user` stays sync.

## Migration plan

**Strategy**: strangler, in two slices on one branch.
**Phases**:
1. Tasks 1 to 5: the request session, the repository, overload handling, streams, and the tiny pool test. Stores still open their own sessions, which is today's behavior.
2. Tasks 6 to 8: move the 16 sites, extend the test, prove with e2e.
**Rollback**: revert the branch; there is no data or schema to undo.
**Risks**: a store or service that keeps an ORM object across a commit, or closes the session it was given, breaks in phase 2; the full suite and the store scenarios catch it.

## Follow-up

- [ ] `/sync`: add to `backend/database/AGENTS.md` that every session comes from `data_session()` or `get_db`, never a new `SessionLocal()` in a request path, and that a database querying dependency is never `async def`.
- [ ] Consider a test that fails when a new `SessionLocal()` call appears outside `backend/database/`, `backend/scripts/`, and Alembic.
- [ ] Spec 0011 verify is blocked on the e2e step until this ships.

## Rationale

Reasoning and options: see [rationale.md](rationale.md).
