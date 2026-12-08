# 0022. Rationale: one database session per request

## Context

The backend gets database sessions from three places that share one SQLAlchemy pool (10 connections plus 20 overflow, 30 second timeout):
- `get_db`, a request dependency used by login, permission and project access checks, audit, and memberships. It holds its connection from the first query until the response is done.
- `PostgresProjectRepository`, which uses a thread local `scoped_session`.
- 16 modules that open their own `SessionLocal()` (object repository store, chat, bug reports, visual, accessibility, token usage, and several services).

So most project routes need two connections at once: the auth session's, then the repository's. On 2026-12-08 the browser startup (dozens of parallel reads, several e2e workers) filled all 30 connections with requests that each held one and waited for a second. A thread dump showed them blocked in the pool at `authorize_project` → `require_project_access` → `PostgresProjectRepository.get_project`. Nothing frees until the 30 second timeout, which answers 500. Runs pass or hang by timing. Two related bugs were fixed the same day (repository reads never released their thread session, and `get_current_user` was `async def`, freezing the event loop while it waited for a connection); they made the hang rarer, not impossible.

Forces: about 185 guarded routes share the shape; background workers, agents, and run threads also use the repositories with no request; 6 SSE streams keep requests open for minutes; the JSON provider uses a SQLite fallback for login data, so the fix must work there too; `AGENTS.md` requires rolling back after any SQLAlchemy error. Not deciding leaves the app and the e2e suite hanging under ordinary startup load.

## Options considered

### Option 1: One session per request (context variable)

Open one session per request; `get_db`, the repository, and stores all use it through one accessor; code with no request gets short sessions.

**Pros**: a request needs one connection, so the deadlock can't form; the standard FastAPI and SQLAlchemy pattern; one rule for all session sources.
**Cons**: touches 18 session sites; shared commits couple the route's and the repository's writes; streams and child threads need explicit rules.

### Option 2: Two pools

Give repositories and stores their own engine and pool, separate from the auth pool.

**Pros**: mechanical change (swap the session factory); no transaction coupling.
**Cons**: doubles the connections; a background worker that writes an audit entry while holding a repository session can still form a cycle across the two pools; leaves two connections per request.

### Option 3: Release the auth session before the route body

Auth dependencies end their read transaction so the connection returns before the repository call.

**Pros**: smallest change.
**Cons**: rollback expires the `user` object, and routes that change `user` need care; route bodies that query `db` and then call the repository still nest.

### Option 4: Cap concurrent requests below the pool size

A middleware semaphore keeps in flight requests under the pool size.

**Pros**: quick; provably prevents the jam while each request needs at most two connections.
**Cons**: throttles the whole server; long SSE streams must be excluded or they starve it; treats the symptom.

## Rationale

The cause is structural: a request needs two connections from one pool. Option 1 removes that need for every route at once; options 2 and 3 move the cycle somewhere rarer (a worker writing an audit row, a route that queries before the repository), and option 4 throttles instead of fixing. The cost of option 1 is the shared transaction, and the engineer's choices keep it small: per call commits stay (so a commit still returns the connection between calls), errors roll back the whole request session (already the `AGENTS.md` rule), streams end the session before streaming, and child work never inherits it. Outside a request nothing changes from today's corrected behavior, so workers and agents carry no new risk.

Decided during writing:
- **A pure ASGI middleware sets a lazy holder** (added after the cross check): FastAPI runs sync dependencies on worker threads with a copied context, so a `ContextVar.set()` in `get_db` never reaches the route. A holder set before the app runs is shared by reference. Runner up: an async generator dependency, which ties correctness to FastAPI's dependency order and opens a session for every `get_db` route.
- **The context variable holds an `active` flag, not just the session**: streams and `run_in_context` copies keep the variable, so "ended" must be visible to them. Runner up: clearing the variable only, which a copied context would not see.
- **The explicit transaction flag moves into `session.info`**: today it lives on the shared repository object, so one thread's transaction stopped every other thread from releasing its session. Runner up: a thread local flag, which breaks once a request spans several worker threads.
- **`Retry-After: 5`**: long enough to let a burst drain, short enough for a page to recover by itself. Runner up: matching `pool_timeout` (30s), which makes the UI feel stuck.
- **The tiny pool test uses SQLite with `PostgresProjectRepository`**, like `test_postgres_repository.py`: a one connection pool makes the old design fail on every run, not by timing. Runner up: a load test against PostgreSQL, which is timing dependent.
