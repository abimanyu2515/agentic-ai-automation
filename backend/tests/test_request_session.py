"""One database session per request (spec 0022).

The small app below carries only the request session middleware, so each
scenario checks one session lifetime rule. The real app tests at the end run on
a one connection pool: any request that needs a second connection waits for
itself and fails, which is the deadlock the spec removes."""

import ast
import asyncio
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import BackgroundTasks, Depends, FastAPI
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from sqlalchemy.orm import Session, scoped_session, sessionmaker
from sqlalchemy.pool import QueuePool

from backend.database import request_session
from backend.database.request_session import (
    RequestSession,
    RequestSessionMiddleware,
    current_session,
    data_session,
    detach_request_session,
    end_request_session,
    is_pool_timeout,
    pool_status,
    request_session_scope,
)
from backend.services.llm_context import run_in_context


def _tiny_engine(path):
    return create_engine(
        f"sqlite:///{path}",
        poolclass=QueuePool, pool_size=1, max_overflow=0, pool_timeout=3,
        connect_args={"check_same_thread": False},
    )


@pytest.fixture
def tiny_factory(tmp_path, monkeypatch):
    engine = _tiny_engine(tmp_path / "tiny.db")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE notes (id INTEGER PRIMARY KEY, body TEXT)"))
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    monkeypatch.setattr(request_session, "_session_factory", factory)
    yield factory
    engine.dispose()


def _small_app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(RequestSessionMiddleware)
    return app


def test_a_sync_dependency_and_the_route_share_one_session(tiny_factory):
    # AC-2: the dependency runs on one worker thread, the route on another;
    # both see the session the holder opened.
    app = _small_app()
    seen = {}

    def dependency(db: Session = Depends(request_session_scope)):
        seen["dependency"] = db
        return db

    @app.get("/same")
    def same(db: Session = Depends(dependency)):
        seen["route"] = current_session()
        with data_session() as store_session:
            seen["store"] = store_session
        return {"ok": True}

    assert TestClient(app).get("/same").status_code == 200
    assert seen["dependency"] is seen["route"] is seen["store"]


def test_outside_a_request_each_outermost_call_gets_its_own_short_session(tiny_factory):
    # AC-3
    assert current_session() is None
    with data_session() as outer:
        with data_session() as inner:
            assert inner is outer
        outer.execute(text("SELECT 1"))
    with data_session() as later:
        assert later is not outer
    assert tiny_factory.kw["bind"].pool.checkedout() == 0


def test_a_store_commit_inside_a_request_keeps_the_session_usable(tiny_factory):
    # AC-4: the commit hands the connection back; the next read in the same
    # request reopens it on the same session.
    app = _small_app()
    engine = tiny_factory.kw["bind"]

    @app.post("/notes")
    def add_note(db: Session = Depends(request_session_scope)):
        with data_session() as session:
            session.execute(text("INSERT INTO notes (body) VALUES ('a')"))
            session.commit()
        checked_out_after_commit = engine.pool.checkedout()
        count = db.execute(text("SELECT count(*) FROM notes")).scalar()
        return {"count": count, "after_commit": checked_out_after_commit}

    response = TestClient(app).post("/notes")
    assert response.json() == {"count": 1, "after_commit": 0}
    assert engine.pool.checkedout() == 0


def test_a_database_error_rolls_back_and_the_request_goes_on(tiny_factory, monkeypatch):
    # AC-5: a failing repository call rolls back the request session; the
    # uncommitted insert before it is gone and a later query works.
    from backend.database.db import Base
    from backend.database.db_models import ProjectDB
    from backend.database.sqlite_schema_sync import prepare_sqlite_fallback
    from backend.repository import postgres_project_repository as postgres_repository
    from backend.repository.postgres_project_repository import PostgresProjectRepository

    prepare_sqlite_fallback(tiny_factory.kw["bind"], Base.metadata)
    monkeypatch.setattr(postgres_repository, "db_session", scoped_session(tiny_factory))
    repo = PostgresProjectRepository()
    existing = uuid4()
    with tiny_factory() as session:
        session.add(ProjectDB(id=existing, name="kept", description="d"))
        session.commit()
    app = _small_app()

    @app.get("/fails")
    def fails(db: Session = Depends(request_session_scope)):
        db.execute(text("INSERT INTO notes (body) VALUES ('lost')"))
        db.add(ProjectDB(id=existing, name="duplicate", description="d"))
        error = None
        try:
            repo.commit()  # the duplicate primary key fails the flush
        except Exception as exc:
            error = type(exc).__name__
        return {
            "error": error,
            "same_session": repo.session is db,
            "notes": db.execute(text("SELECT count(*) FROM notes")).scalar(),
            "projects": [p.name for p in repo.list_projects()],
        }

    body = TestClient(app).get("/fails").json()
    assert body == {"error": "IntegrityError", "same_session": True, "notes": 0, "projects": ["kept"]}


def test_background_tasks_and_threads_never_get_the_request_session(tiny_factory):
    # AC-7
    app = _small_app()
    seen = {}

    def in_background():
        seen["background"] = current_session()

    @app.get("/work")
    def work(background_tasks: BackgroundTasks, db: Session = Depends(request_session_scope)):
        db.execute(text("SELECT 1"))
        with ThreadPoolExecutor(max_workers=1) as pool:
            seen["run_in_context"] = pool.submit(run_in_context(current_session)).result()
        thread = threading.Thread(target=lambda: seen.setdefault("thread", current_session()))
        thread.start()
        thread.join()
        seen["route"] = current_session()
        background_tasks.add_task(in_background)
        return {}

    assert TestClient(app).get("/work").status_code == 200
    assert seen["route"] is not None
    assert seen["run_in_context"] is None
    assert seen["thread"] is None
    assert seen["background"] is None


def test_the_session_ends_before_background_tasks_run(tiny_factory):
    # A long background job must not hold the request's connection.
    app = _small_app()
    engine = tiny_factory.kw["bind"]
    seen = {}

    @app.get("/held")
    def held(background_tasks: BackgroundTasks, db: Session = Depends(request_session_scope)):
        db.execute(text("SELECT 1"))  # opens a transaction: the connection is held
        background_tasks.add_task(lambda: seen.setdefault("checked_out", engine.pool.checkedout()))
        return {}

    assert TestClient(app).get("/held").status_code == 200
    assert seen["checked_out"] == 0


def test_end_request_session_commits_and_frees_the_connection(tiny_factory):
    # AC-6, the primitive: what streaming routes call before returning.
    app = _small_app()
    engine = tiny_factory.kw["bind"]

    @app.post("/end")
    def end(db: Session = Depends(request_session_scope)):
        db.execute(text("INSERT INTO notes (body) VALUES ('kept')"))
        end_request_session()
        return {"checked_out": engine.pool.checkedout(), "after": current_session()}

    assert TestClient(app).post("/end").json() == {"checked_out": 0, "after": None}
    with tiny_factory() as session:
        assert session.execute(text("SELECT body FROM notes")).scalars().all() == ["kept"]


# ---------------------------------------------------------------- real app


TINY_POOL_TIMEOUT = 3


@pytest.fixture(scope="module")
def tiny_app_database(tmp_path_factory):
    """The real schema and seeded roles on a one connection SQLite pool.
    Module scope: seeding hashes the dev passwords, which is slow."""
    import backend.database.db_models  # noqa: F401
    from backend.database.db import Base
    from backend.database.db_seeder import seed_database
    from backend.database.sqlite_schema_sync import prepare_sqlite_fallback

    engine = _tiny_engine(tmp_path_factory.mktemp("tinypool") / "app.db")
    prepare_sqlite_fallback(engine, Base.metadata)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    with factory() as session:
        seed_database(session)
    yield factory
    engine.dispose()


@pytest.fixture
def tiny_app(tiny_app_database, monkeypatch):
    """The real app with PostgresProjectRepository, the stores and the login
    checks all on the one connection pool, and a tester assigned to a project."""
    from backend.database.db_models import ProjectDB, ProjectUserDB, RoleDB, UserDB
    from backend.dependencies.auth_dependencies import get_db
    from backend.main import app
    from backend.repository import postgres_project_repository as postgres_repository
    from backend.repository import project_repository as repo_module
    from backend.repository.postgres_project_repository import PostgresProjectRepository
    from backend.services.auth_service import create_access_token

    factory = tiny_app_database
    monkeypatch.setattr(request_session, "_session_factory", factory)
    monkeypatch.setattr(postgres_repository, "db_session", scoped_session(factory))
    monkeypatch.setattr(repo_module, "_active_project_repo", PostgresProjectRepository())
    saved_override = app.dependency_overrides.pop(get_db, None)

    project_id = uuid4()
    with factory() as session:
        tester = UserDB(id=uuid4(), email=f"{uuid4().hex}@example.com", full_name="Tester",
                        role="Tester", password_hash="unused", is_active=True)
        session.add(tester)
        session.add(ProjectDB(id=project_id, name="Tiny pool", description="d", owner_id=None,
                              framework="playwright", target_url=f"https://{project_id.hex}.example.com"))
        session.flush()
        role = session.query(RoleDB).filter(RoleDB.name == "Tester").one()
        session.add(ProjectUserDB(project_id=project_id, user_id=tester.id, role_id=role.id))
        session.commit()
        headers = {"Authorization": f"Bearer {create_access_token(data={'sub': tester.email, 'role': 'Tester'})}"}

    yield app, project_id, headers, factory.kw["bind"]
    if saved_override is not None:
        app.dependency_overrides[get_db] = saved_override


def _get_all(app, paths, headers, rounds=4):
    client = TestClient(app)
    with ThreadPoolExecutor(max_workers=len(paths) * 2) as pool:
        futures = [pool.submit(client.get, path, headers=headers) for _ in range(rounds) for path in paths]
        return [(future.result().status_code, future.result().text[:200]) for future in futures]


def test_concurrent_project_reads_on_a_one_connection_pool(tiny_app):
    # AC-1, AC-2, AC-10: login, permission, project access, the repository and
    # the object repository store share one connection. On the old design the
    # first request waits for its own second connection and fails.
    app, project_id, headers, engine = tiny_app
    paths = [
        "/api/v1/projects",
        f"/api/v1/projects/{project_id}",
        f"/api/v1/projects/{project_id}/object-repository/pages",
    ]
    results = _get_all(app, paths, headers)
    assert all(code == 200 for code, _ in results), results
    assert engine.pool.checkedout() == 0


class _WatchedEvents(list):
    """A batch event list that signals once the stream body reads it. The
    route's own check reads its length once; the stream body reads it next."""

    def __init__(self, *items):
        super().__init__(items)
        self.length_reads = 0
        self.streaming = threading.Event()

    def __len__(self):
        self.length_reads += 1
        if self.length_reads >= 2:
            self.streaming.set()
        return super().__len__()


def test_an_open_stream_holds_no_connection(tiny_app):
    # AC-6: the batch stream passes its checks, ends the request session, and
    # streams. With the only connection free, another request answers 200.
    # TestClient buffers a streamed body until it ends, so the stream runs on
    # its own thread.
    from backend.services.execution_service import active_batch_events

    app, project_id, headers, engine = tiny_app
    batch_id = str(uuid4())
    events = _WatchedEvents({"status": "Running", "project_id": str(project_id), "log": "started"})
    active_batch_events[batch_id] = events
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            stream = pool.submit(
                TestClient(app).get, f"/api/v1/projects/{project_id}/batches/{batch_id}/stream", headers=headers,
            )
            assert events.streaming.wait(timeout=10), "the stream body never started"
            assert engine.pool.checkedout() == 0
            other = TestClient(app).get(f"/api/v1/projects/{project_id}", headers=headers)
            events.append({"status": "Completed", "project_id": str(project_id)})
            body = stream.result(timeout=10).text
        assert other.status_code == 200
        assert "Connecting" in body and "Completed" in body
    finally:
        active_batch_events.pop(batch_id, None)


def test_an_exhausted_pool_answers_503(tiny_app, caplog):
    # AC-8: hold the only connection, then ask.
    app, project_id, headers, engine = tiny_app
    held = engine.connect()
    try:
        with caplog.at_level(logging.WARNING, logger="backend.database.request_session"):
            started = time.monotonic()
            response = TestClient(app).get(f"/api/v1/projects/{project_id}", headers=headers)
            waited = time.monotonic() - started
    finally:
        held.close()
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
    assert response.json() == {"detail": "The server is busy, try again shortly"}
    assert waited >= TINY_POOL_TIMEOUT - 0.5
    warnings = [r for r in caplog.records if r.getMessage().startswith("Database pool exhausted:")]
    assert len(warnings) == 1
    assert "Checked out connections: 1" in warnings[0].getMessage()


def test_the_json_provider_shares_one_connection_too(tiny_app_database, tmp_path, monkeypatch):
    # AC-9: JSON projects, login data on the SQLite fallback, one connection.
    from backend.database.db_models import ProjectUserDB, RoleDB, UserDB
    from backend.dependencies.auth_dependencies import get_db
    from backend.main import app
    from backend.repository import project_repository as repo_module
    from backend.repository.project_repository import JSONProjectRepository
    from backend.services.auth_service import create_access_token

    factory = tiny_app_database
    monkeypatch.setattr(request_session, "_session_factory", factory)
    repo = JSONProjectRepository(tmp_path / "store.json")
    monkeypatch.setattr(repo_module, "_active_project_repo", repo)
    saved_override = app.dependency_overrides.pop(get_db, None)
    try:
        project = repo.create_project(
            name="Json tiny", description="d", framework="playwright",
            target_url=f"https://{uuid4().hex}.example.com",
        )
        with factory() as session:
            tester = UserDB(id=uuid4(), email=f"{uuid4().hex}@example.com", full_name="Tester",
                            role="Tester", password_hash="unused", is_active=True)
            session.add(tester)
            role = session.query(RoleDB).filter(RoleDB.name == "Tester").one()
            session.add(ProjectUserDB(project_id=project.id, user_id=tester.id, role_id=role.id))
            session.commit()
            headers = {"Authorization": f"Bearer {create_access_token(data={'sub': tester.email, 'role': 'Tester'})}"}
        paths = [
            "/api/v1/projects",
            f"/api/v1/projects/{project.id}",
            f"/api/v1/projects/{project.id}/object-repository/pages",
        ]
        results = _get_all(app, paths, headers)
        assert all(code == 200 for code, _ in results), results
    finally:
        if saved_override is not None:
            app.dependency_overrides[get_db] = saved_override


# ------------------------------------------------- session lifetime edges


def test_a_route_that_never_touches_the_database_opens_no_session(tiny_factory, monkeypatch):
    # The session is lazy: static files and health checks cost no connection.
    opened = []

    def counting_factory():
        opened.append(True)
        return tiny_factory()

    monkeypatch.setattr(request_session, "_session_factory", counting_factory)
    app = _small_app()

    @app.get("/plain")
    def plain():
        return {"ok": True}

    assert TestClient(app).get("/plain").status_code == 200
    assert opened == []


def test_a_route_that_fails_still_rolls_back_and_frees_the_connection(tiny_factory):
    # AC-5: an unhandled error discards the request's uncommitted work, and the
    # middleware still returns the connection to the pool.
    app = _small_app()
    engine = tiny_factory.kw["bind"]

    @app.post("/boom")
    def boom(db: Session = Depends(request_session_scope)):
        db.execute(text("INSERT INTO notes (body) VALUES ('lost')"))
        raise RuntimeError("boom")

    response = TestClient(app, raise_server_exceptions=False).post("/boom")

    assert response.status_code == 500
    assert engine.pool.checkedout() == 0
    with tiny_factory() as session:
        assert session.execute(text("SELECT count(*) FROM notes")).scalar() == 0


def test_get_db_hands_out_the_request_session(tiny_factory):
    # AC-2: the login and permission checks use the same session as the route.
    from backend.dependencies.auth_dependencies import get_db

    app = _small_app()
    seen = {}

    @app.get("/db")
    def route(db: Session = Depends(get_db)):
        seen["same"] = db is current_session()
        return {}

    assert TestClient(app).get("/db").status_code == 200
    assert seen["same"] is True


def test_request_session_scope_without_the_middleware_opens_and_closes_its_own(tiny_factory):
    engine = tiny_factory.kw["bind"]
    scope = request_session_scope()

    session = next(scope)
    session.execute(text("SELECT 1"))
    assert engine.pool.checkedout() == 1
    scope.close()

    assert engine.pool.checkedout() == 0


def test_data_session_outside_a_request_closes_its_session_when_the_call_fails(tiny_factory):
    # AC-3: a failing store call outside a request leaves nothing idle in transaction.
    engine = tiny_factory.kw["bind"]

    with pytest.raises(RuntimeError):
        with data_session() as failed:
            failed.execute(text("SELECT 1"))
            raise RuntimeError("store failed")

    assert engine.pool.checkedout() == 0
    with data_session() as later:
        assert later is not failed


def test_end_request_session_outside_a_request_does_nothing(tiny_factory):
    end_request_session()

    assert current_session() is None
    assert tiny_factory.kw["bind"].pool.checkedout() == 0


class _SessionWhoseCommitFails:
    def __init__(self):
        self.calls = []

    def commit(self):
        self.calls.append("commit")
        raise OperationalError("COMMIT", {}, Exception("connection lost"))

    def rollback(self):
        self.calls.append("rollback")

    def close(self):
        self.calls.append("close")


def test_a_failed_commit_when_a_stream_ends_the_session_rolls_back_and_closes(monkeypatch):
    # AC-6: end_request_session() must never leave the connection checked out,
    # and ending twice is harmless.
    fake = _SessionWhoseCommitFails()
    monkeypatch.setattr(request_session, "_session_factory", lambda: fake)
    holder = RequestSession()
    holder.get()

    holder.end(commit=True)
    holder.end(commit=True)

    assert fake.calls == ["commit", "rollback", "close"]
    assert holder.get() is None


def test_detached_work_that_fails_leaves_the_request_session_in_place(tiny_factory):
    # AC-7: detaching is scoped to the call; the route keeps its session after.
    app = _small_app()
    seen = {}

    def explode():
        seen["inside"] = current_session()
        raise ValueError("job failed")

    @app.get("/detach")
    def route(db: Session = Depends(request_session_scope)):
        try:
            detach_request_session(explode)()
        except ValueError:
            pass
        seen["after"] = current_session() is db
        return {}

    assert TestClient(app).get("/detach").status_code == 200
    assert seen == {"inside": None, "after": True}


@pytest.mark.parametrize("scope_type", ["lifespan", "websocket"])
def test_non_http_scopes_pass_through_without_a_request_session(scope_type):
    seen = {}

    async def inner(scope, receive, send):
        seen["session"] = current_session()
        seen["called"] = True

    asyncio.run(RequestSessionMiddleware(inner)({"type": scope_type}, None, None))

    assert seen == {"session": None, "called": True}


# ------------------------------------------------------------ overload


def _timeout():
    return PoolTimeoutError("QueuePool limit of size 1 overflow 0 reached")


def _wrapped(cause=None, context=None):
    exc = RuntimeError("wrapper")
    exc.__cause__ = cause
    exc.__context__ = context
    return exc


def _cycle():
    first, second = RuntimeError("a"), RuntimeError("b")
    first.__context__, second.__context__ = second, first
    return first


@pytest.mark.parametrize(
    "exc, expected",
    [
        (_timeout(), True),
        (_wrapped(cause=_timeout()), True),
        (_wrapped(context=_timeout()), True),
        (_wrapped(cause=_wrapped(context=_timeout())), True),
        (RuntimeError("unrelated"), False),
        (None, False),
        (_cycle(), False),
    ],
    ids=["direct", "as cause", "as context", "two levels down", "unrelated", "none", "cyclic chain"],
)
def test_is_pool_timeout_finds_a_pool_timeout_anywhere_in_the_chain(exc, expected):
    assert is_pool_timeout(exc) is expected


def test_pool_status_reports_the_engine_pool(tiny_factory):
    # AC-8: the 503 log line carries size and checked out counts.
    assert "Pool size: 1" in pool_status()


def test_pool_status_is_unknown_when_the_factory_has_no_engine(monkeypatch):
    monkeypatch.setattr(request_session, "_session_factory", lambda: None)

    assert pool_status() == "unknown"


def test_a_pool_timeout_after_the_first_byte_is_only_logged(tiny_factory, caplog):
    # AC-8: once a stream has started there is nobody to answer 503 to, so the
    # middleware logs one pool status warning.
    app = _small_app()

    @app.get("/stream")
    def stream():
        def body():
            yield b"first"
            raise _timeout()

        return StreamingResponse(body())

    with caplog.at_level(logging.WARNING, logger="backend.database.request_session"):
        with pytest.raises(PoolTimeoutError):
            TestClient(app).get("/stream")

    warnings = [r for r in caplog.records if r.getMessage().startswith("Database pool exhausted:")]
    assert len(warnings) == 1
    assert "Pool size: 1" in warnings[0].getMessage()


def test_a_pool_timeout_before_the_first_byte_is_left_to_the_exception_handler(tiny_factory, caplog):
    # AC-8: the 503 handler logs it; the middleware must not log it a second time.
    app = _small_app()

    @app.get("/early")
    def early():
        raise _timeout()

    with caplog.at_level(logging.WARNING, logger="backend.database.request_session"):
        response = TestClient(app, raise_server_exceptions=False).get("/early")

    assert response.status_code == 500  # the small app has no 503 handler
    assert not [r for r in caplog.records if r.getMessage().startswith("Database pool exhausted:")]


# ------------------------------------------------ project repository


@pytest.fixture
def project_repo(tmp_path, monkeypatch):
    """PostgresProjectRepository on its own SQLite file with room for a few
    threads, so a test can watch one thread's transaction from another."""
    from backend.database.db import Base
    from backend.database.sqlite_schema_sync import prepare_sqlite_fallback
    from backend.repository import postgres_project_repository as postgres_repository
    from backend.repository.postgres_project_repository import PostgresProjectRepository

    engine = create_engine(
        f"sqlite:///{tmp_path / 'repo.db'}",
        poolclass=QueuePool, pool_size=4, max_overflow=0, pool_timeout=3,
        connect_args={"check_same_thread": False},
    )
    prepare_sqlite_fallback(engine, Base.metadata)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    registry = scoped_session(factory)
    monkeypatch.setattr(request_session, "_session_factory", factory)
    monkeypatch.setattr(postgres_repository, "db_session", registry)
    yield PostgresProjectRepository(), factory, registry
    registry.remove()
    engine.dispose()


def _new_project(repo, name):
    return repo.create_project(
        name=name, description="d", target_url=f"https://{uuid4().hex}.example.com",
    )


def test_a_repository_read_on_a_worker_thread_leaves_no_session_behind(project_repo):
    # AC-3: outside a request the thread's fallback session is released after
    # the outermost call, so no connection sits idle in transaction.
    repo, factory, registry = project_repo

    def read_then_check():
        repo.list_projects()
        return registry.registry.has()

    with ThreadPoolExecutor(max_workers=1) as pool:
        assert pool.submit(read_then_check).result() is False
    assert factory.kw["bind"].pool.checkedout() == 0


def test_one_threads_open_transaction_does_not_hold_back_another_threads_commit(project_repo):
    # The explicit transaction flag lives on each session, not on the shared
    # repository object, so thread B's write commits even while thread A has
    # begin_transaction() open.
    repo, _, _ = project_repo
    with ThreadPoolExecutor(max_workers=1) as thread_a, ThreadPoolExecutor(max_workers=1) as thread_b:
        thread_a.submit(repo.begin_transaction).result()
        created = thread_b.submit(_new_project, repo, "from thread b").result()
        thread_a.submit(repo.rollback).result()

    # Read back on this thread's own fresh session: only a committed row shows.
    assert repo.get_project(created.id) is not None


def test_an_explicit_transaction_inside_a_request_rolls_back_on_the_request_session(project_repo):
    # AC-4 and AC-5: begin, write, roll back inside a request. The write is
    # gone and the route keeps using the same, still open, request session.
    repo, factory, _ = project_repo
    app = _small_app()

    @app.post("/tx")
    def route(db: Session = Depends(request_session_scope)):
        repo.begin_transaction()
        _new_project(repo, "rolled back")
        repo.rollback()
        return {
            "same_session": repo.session is db,
            "projects": [p.name for p in repo.list_projects()],
            "flag_cleared": "explicit_transaction" not in db.info,
        }

    body = TestClient(app).post("/tx").json()

    assert body == {"same_session": True, "projects": [], "flag_cleared": True}
    assert factory.kw["bind"].pool.checkedout() == 0


# --------------------------------------------------------- source guards


BACKEND = Path(__file__).resolve().parents[1]
_ALLOWED_SESSIONLOCAL = ("database", "scripts", "tests", "alembic", "playwrightt")


def _calls_named(tree, name):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if called == name:
                yield node


def test_no_module_in_a_request_path_opens_its_own_sessionlocal():
    # AC-2: a fresh SessionLocal() in a request path brings the deadlock back.
    # Only the database package, scripts, Alembic and migrate_* may open one.
    offenders = []
    for path in BACKEND.rglob("*.py"):
        relative = path.relative_to(BACKEND)
        if relative.parts[0] in _ALLOWED_SESSIONLOCAL or path.name.startswith("migrate_"):
            continue
        if any(part in {"node_modules", ".venv", "__pycache__"} for part in relative.parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        offenders += [f"{relative}:{call.lineno}" for call in _calls_named(tree, "SessionLocal")]

    assert offenders == []


def _own_calls(function, name):
    """Calls to name in function's own body, not inside nested functions."""
    found, stack = [], list(function.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            func = node.func
            called = func.id if isinstance(func, ast.Name) else getattr(func, "attr", None)
            if called == name:
                found.append(node.lineno)
        stack.extend(ast.iter_child_nodes(node))
    return found


def test_every_streaming_route_ends_the_request_session_before_it_streams():
    # AC-6: an open stream must hold no connection, so each route that returns
    # a StreamingResponse calls end_request_session() before building it.
    tree = ast.parse((BACKEND / "main.py").read_text(encoding="utf-8"))
    streaming, missing = [], []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        streams = _own_calls(node, "StreamingResponse")
        if not streams:
            continue
        streaming.append(node.name)
        ends = _own_calls(node, "end_request_session")
        if not ends or min(ends) > min(streams):
            missing.append(f"{node.name}:{node.lineno}")

    assert streaming, "no streaming routes found in backend/main.py"
    assert missing == []
