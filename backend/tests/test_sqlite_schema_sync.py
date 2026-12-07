"""Spec 0019: the SQLite fallback schema is brought up to the model at startup.

Every test builds its own engine on a temporary file or in memory database;
none touches `backend/database/local_fallback.db`.
"""
import json
import logging
import sqlite3
import threading
import time
from uuid import uuid4

import pytest
from sqlalchemy import (
    JSON, Boolean, Column, Index, Integer, MetaData, String, Table, create_engine, event,
    inspect, text,
)
from sqlalchemy.orm import sessionmaker

import backend.database.db_models  # noqa: F401
from backend.database import sqlite_schema_sync as sync
from backend.database.db import Base
from backend.database.db_models import ProjectDB
from backend.database.sqlite_schema_sync import (
    SchemaSyncError, addable_problem, load_baseline, sync_sqlite_schema, write_baseline,
)
from backend.tests.test_project_user_assignment import OLD_PROJECTS_DDL

LOGGER = "backend.database.sqlite_schema_sync"


def _file_engine(tmp_path, name="fallback.db"):
    return create_engine(f"sqlite:///{tmp_path / name}")


def _old_projects(engine, rows=1):
    ids = []
    with engine.begin() as conn:
        conn.execute(text(OLD_PROJECTS_DDL))
        for _ in range(rows):
            pid = uuid4().hex
            ids.append(pid)
            conn.execute(text(
                "INSERT INTO projects (id, name, description, line_of_business, framework, "
                "target_url, created_at, updated_at, is_deleted) VALUES "
                "(:id, 'Alpha', '', 'lob', 'playwright', 'https://a.example', "
                "'2026-01-01 00:00:00', '2026-01-01 00:00:00', 0)"
            ), {"id": pid})
    return ids


def _live_columns(engine, table):
    return {c["name"] for c in inspect(engine).get_columns(table)}


def _backups(tmp_path):
    return sorted(tmp_path.glob("*.bak-*"))


# AC-1, AC-8, AC-10 ---------------------------------------------------------

def test_old_projects_table_gets_every_model_column_and_keeps_its_row(tmp_path, caplog):
    engine = _file_engine(tmp_path)
    [pid] = _old_projects(engine)
    before = _live_columns(engine, "projects")

    with caplog.at_level(logging.INFO, logger=LOGGER):
        sync_sqlite_schema(engine)

    model = {c.name for c in Base.metadata.tables["projects"].columns}
    assert model <= _live_columns(engine, "projects")
    with engine.connect() as conn:
        row = conn.execute(text("SELECT name, visual_mask_selectors, bug_auto_submit_min_confidence "
                                "FROM projects WHERE id = :id"), {"id": pid}).one()
    assert row.name == "Alpha"
    assert row.visual_mask_selectors == "[]"
    assert row.bug_auto_submit_min_confidence == pytest.approx(0.85)

    db = sessionmaker(bind=engine)()
    from uuid import UUID
    assert db.get(ProjectDB, UUID(pid)).name == "Alpha"
    db.close()

    messages = [r.getMessage() for r in caplog.records if r.name == LOGGER]
    assert "added column projects.visual_enabled" in messages
    assert "created index uq_projects_owner_target_url" in messages or not any(
        i.name == "uq_projects_owner_target_url" for i in Base.metadata.tables["projects"].indexes
    )

    [backup] = _backups(tmp_path)
    assert backup.name.startswith("fallback.db.bak-")
    with sqlite3.connect(backup) as old:
        assert {r[1] for r in old.execute("PRAGMA table_info(projects)")} == before
    assert any(str(backup) in m for m in messages)
    engine.dispose()


# AC-5, AC-10 ---------------------------------------------------------------

def test_second_run_is_a_silent_no_op(tmp_path, caplog):
    engine = _file_engine(tmp_path)
    _old_projects(engine)
    sync_sqlite_schema(engine)
    backups = _backups(tmp_path)

    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        sync_sqlite_schema(engine)

    assert [r for r in caplog.records if r.name == LOGGER] == []
    assert _backups(tmp_path) == backups
    engine.dispose()


def test_fresh_create_all_database_needs_nothing(tmp_path, caplog):
    engine = _file_engine(tmp_path)
    Base.metadata.create_all(engine)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        sync_sqlite_schema(engine)
    assert [r for r in caplog.records if r.name == LOGGER] == []
    assert _backups(tmp_path) == []
    engine.dispose()


# AC-2 ----------------------------------------------------------------------

def _indexed_metadata():
    md = MetaData()
    t = Table("items", md, Column("id", Integer, primary_key=True), Column("owner", String),
              Column("url", String), Column("tag", String))
    Index("uq_items_owner_url", t.c.owner, t.c.url, unique=True)
    Index("ix_items_tag", t.c.tag)
    return md


def test_missing_indexes_are_created(tmp_path, caplog):
    engine = _file_engine(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, owner VARCHAR, url VARCHAR, tag VARCHAR)"))
    with caplog.at_level(logging.INFO, logger=LOGGER):
        sync_sqlite_schema(engine, _indexed_metadata())
    names = {i["name"] for i in inspect(engine).get_indexes("items")}
    assert {"uq_items_owner_url", "ix_items_tag"} <= names
    messages = [r.getMessage() for r in caplog.records if r.name == LOGGER]
    assert "created index uq_items_owner_url" in messages
    assert "created index ix_items_tag" in messages
    engine.dispose()


def test_unique_index_broken_by_rows_warns_and_is_skipped(tmp_path, caplog):
    engine = _file_engine(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, owner VARCHAR, url VARCHAR, tag VARCHAR)"))
        conn.execute(text("INSERT INTO items (owner, url) VALUES ('a', 'u'), ('a', 'u')"))
    with caplog.at_level(logging.INFO, logger=LOGGER):
        sync_sqlite_schema(engine, _indexed_metadata())
    names = {i["name"] for i in inspect(engine).get_indexes("items")}
    assert "uq_items_owner_url" not in names
    assert "ix_items_tag" in names
    warnings = [r for r in caplog.records if r.name == LOGGER and r.levelno == logging.WARNING]
    assert len(warnings) == 1
    assert "uq_items_owner_url" in warnings[0].getMessage() and "items" in warnings[0].getMessage()
    engine.dispose()


# AC-3 ----------------------------------------------------------------------

def _two_column_live(engine):
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE things (id INTEGER PRIMARY KEY, name VARCHAR)"))
        conn.execute(text("INSERT INTO things (name) VALUES ('x')"))


@pytest.mark.parametrize("extra, reason, hint", [
    (lambda: Column("must", String, nullable=False), "NOT NULL",
     "make it nullable or give it a constant server_default"),
    (lambda: Column("stamp", String, server_default=text("CURRENT_TIMESTAMP")), "non-constant default",
     "make it nullable or give it a constant server_default"),
    (lambda: Column("code", String, unique=True), "UNIQUE",
     "declare a separate unique Index"),
])
def test_unaddable_column_stops_before_any_change(tmp_path, extra, reason, hint):
    engine = _file_engine(tmp_path)
    _two_column_live(engine)
    md = MetaData()
    col = extra()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String),
          Column("ok", String), col)

    with pytest.raises(SchemaSyncError) as err:
        sync_sqlite_schema(engine, md)

    message = str(err.value)
    assert f"things.{col.name}" in message
    assert reason in message
    assert hint in message
    assert "things.ok" not in message
    assert _live_columns(engine, "things") == {"id", "name"}
    assert _backups(tmp_path) == []
    engine.dispose()


@pytest.mark.parametrize("default", ["'(x)'", "'CURRENT_x'"])
def test_constant_string_defaults_that_look_like_expressions_are_accepted(default):
    md = MetaData()
    t = Table("things", md, Column("id", Integer, primary_key=True),
              Column("label", String, nullable=False, server_default=text(default)))
    assert addable_problem(t, t.c.label) is None


def test_not_null_columns_with_a_constant_python_default_are_added_with_that_value(tmp_path):
    # Like test_cases.test_data (default=dict) and scenarios.jira_sync_retry_count
    # (default=0): an older file without them must still start.
    engine = _file_engine(tmp_path)
    _two_column_live(engine)
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String),
          Column("data", JSON, nullable=False, default=dict),
          Column("rows", JSON, nullable=False, default=list),
          Column("tries", Integer, nullable=False, default=0),
          Column("on", Boolean, nullable=False, default=True),
          Column("kind", String, nullable=False, default="it's"))

    sync_sqlite_schema(engine, md)

    with engine.connect() as conn:
        row = conn.execute(text("SELECT data, rows, tries, \"on\", kind FROM things")).one()
    assert tuple(row) == ("{}", "[]", 0, 1, "it's")
    engine.dispose()


def test_not_null_column_with_a_changing_python_default_is_not_addable():
    md = MetaData()
    t = Table("things", md, Column("id", Integer, primary_key=True),
              Column("stamp", String, nullable=False, default=lambda: str(uuid4())))
    assert "NOT NULL" in addable_problem(t, t.c.stamp)


def test_baselined_not_null_model_columns_are_addable():
    for table, column in (("test_cases", "test_data"), ("test_cases", "test_data_sets"),
                          ("scenarios", "jira_sync_retry_count")):
        t = Base.metadata.tables[table]
        assert addable_problem(t, t.c[column]) is None, f"{table}.{column}"


def test_primary_key_column_is_not_addable():
    md = MetaData()
    t = Table("things", md, Column("id", Integer, primary_key=True), Column("k", Integer, primary_key=True))
    assert "PRIMARY KEY" in addable_problem(t, t.c.k)


# AC-4 ----------------------------------------------------------------------

def test_failure_on_second_alter_rolls_back_the_first(tmp_path, monkeypatch):
    engine = _file_engine(tmp_path)
    _two_column_live(engine)
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String),
          Column("first", String), Column("second", String))

    real = sync._column_ddl

    def broken(column, dialect):
        ddl = real(column, dialect)
        # Passes the in memory trial (generic dialect), fails on the live file.
        return ddl + " REFERENCES" if column.name == "second" and dialect is engine.dialect else ddl

    monkeypatch.setattr(sync, "_column_ddl", broken)
    with pytest.raises(SchemaSyncError) as err:
        sync_sqlite_schema(engine, md)
    assert "things.second" in str(err.value)
    engine.dispose()

    with sqlite3.connect(tmp_path / "fallback.db") as conn:
        assert {r[1] for r in conn.execute("PRAGMA table_info(things)")} == {"id", "name"}


def test_column_added_by_another_process_counts_as_done(tmp_path, monkeypatch, caplog):
    engine = _file_engine(tmp_path)
    _two_column_live(engine)
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String),
          Column("first", String), Column("second", String))

    real_missing = sync._missing_columns

    def racing(eng, metadata):
        found = real_missing(eng, metadata)
        with sqlite3.connect(tmp_path / "fallback.db") as other:
            other.execute("ALTER TABLE things ADD COLUMN first VARCHAR")
        return found

    monkeypatch.setattr(sync, "_missing_columns", racing)
    with caplog.at_level(logging.INFO, logger=LOGGER):
        sync_sqlite_schema(engine, md)
    assert _live_columns(engine, "things") == {"id", "name", "first", "second"}
    messages = [r.getMessage() for r in caplog.records if r.name == LOGGER]
    assert "added column things.second" in messages
    assert "added column things.first" not in messages
    engine.dispose()


def test_locked_database_is_waited_on(tmp_path):
    engine = _file_engine(tmp_path)
    _two_column_live(engine)
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String),
          Column("first", String))

    holder = sqlite3.connect(tmp_path / "fallback.db", isolation_level=None, check_same_thread=False)
    holder.execute("BEGIN IMMEDIATE")
    release = threading.Timer(1.0, lambda: holder.execute("COMMIT"))
    release.start()
    try:
        started = time.monotonic()
        sync_sqlite_schema(engine, md)
        assert time.monotonic() - started >= 0.9
    finally:
        release.join()
        holder.close()
    assert "first" in _live_columns(engine, "things")
    engine.dispose()


def test_column_pass_sends_begin_before_alter(tmp_path):
    engine = _file_engine(tmp_path)
    _two_column_live(engine)
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String),
          Column("first", String))
    statements = []
    event.listen(engine, "before_cursor_execute",
                 lambda conn, cur, stmt, *a: statements.append(stmt.strip().upper()))
    sync_sqlite_schema(engine, md)
    begin = next(i for i, s in enumerate(statements) if s.startswith("BEGIN"))
    alter = next(i for i, s in enumerate(statements) if s.startswith("ALTER TABLE"))
    assert begin < alter
    engine.dispose()


# AC-6 ----------------------------------------------------------------------

def test_non_sqlite_engine_is_left_alone(monkeypatch):
    class FakeEngine:
        class dialect:
            name = "postgresql"

    def boom(*_a, **_k):
        raise AssertionError("must not inspect")

    monkeypatch.setattr(sync, "inspect", boom)
    sync_sqlite_schema(FakeEngine())


# AC-7 ----------------------------------------------------------------------

def _baseline_problems(metadata, baseline):
    problems = []
    for name, table in metadata.tables.items():
        if name not in baseline:
            problems.append(f"table {name} is not in sqlite_schema_baseline.json; "
                            "run python -m backend.database.sqlite_schema_sync --write-baseline")
            continue
        listed = {c.lower() for c in baseline[name]}
        for column in table.columns:
            if column.name.lower() in listed:
                continue
            problem = addable_problem(table, column)
            if problem:
                problems.append(f"{name}.{column.name}: {problem}")
    return problems


def test_every_model_table_is_in_the_baseline():
    baseline = load_baseline()
    missing = [n for n in Base.metadata.tables if n not in baseline]
    assert missing == [], f"tables missing from sqlite_schema_baseline.json: {missing}"


def test_every_new_column_on_a_listed_table_is_addable():
    assert _baseline_problems(Base.metadata, load_baseline()) == []


def test_lint_names_an_unaddable_new_column():
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("must", String, nullable=False))
    problems = _baseline_problems(md, {"things": ["id"]})
    assert len(problems) == 1 and problems[0].startswith("things.must:")


def test_lint_names_an_unlisted_table():
    md = MetaData()
    Table("brand_new", md, Column("id", Integer, primary_key=True))
    problems = _baseline_problems(md, {})
    assert len(problems) == 1 and "brand_new" in problems[0]


def test_write_baseline_adds_new_tables_only(tmp_path):
    path = tmp_path / "baseline.json"
    path.write_text(json.dumps({"things": ["id"]}), encoding="utf-8")
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("later", String))
    Table("brand_new", md, Column("id", Integer, primary_key=True), Column("b", String))

    assert write_baseline(md, path) == ["brand_new"]
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written == {"brand_new": ["b", "id"], "things": ["id"]}

    first = path.read_bytes()
    assert write_baseline(md, path) == []
    assert path.read_bytes() == first


def test_committed_baseline_is_stable():
    before = sync.BASELINE_PATH.read_bytes()
    md = MetaData()
    for t in Base.metadata.tables.values():
        t.to_metadata(md)
    tmp = sync.BASELINE_PATH.with_name("_baseline_check.json")
    tmp.write_bytes(before)
    try:
        assert write_baseline(md, tmp) == []
        assert tmp.read_bytes() == before
    finally:
        tmp.unlink()


# Startup entry point (found by /check verify) ------------------------------

def test_refused_column_leaves_the_file_exactly_as_it_was(tmp_path):
    """create_all must not run before the column check, or new tables land
    in the file even though startup stops."""
    from backend.database.sqlite_schema_sync import prepare_sqlite_fallback

    engine = _file_engine(tmp_path)
    _two_column_live(engine)
    engine.dispose()
    before = (tmp_path / "fallback.db").read_bytes()
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String),
          Column("must", String, nullable=False))
    Table("brand_new", md, Column("id", Integer, primary_key=True))

    with pytest.raises(SchemaSyncError, match="things.must"):
        prepare_sqlite_fallback(engine, md)
    engine.dispose()

    assert (tmp_path / "fallback.db").read_bytes() == before
    assert _backups(tmp_path) == []


def test_table_created_by_another_process_counts_as_done(tmp_path):
    """Two processes starting together: the one that loses the CREATE TABLE
    race still comes up."""
    from backend.database.sqlite_schema_sync import prepare_sqlite_fallback

    engine = _file_engine(tmp_path)
    md = MetaData()
    Table("brand_new", md, Column("id", Integer, primary_key=True), Column("tag", String),
          Index("ix_brand_new_tag", "tag"))
    raced = []

    @event.listens_for(engine, "before_cursor_execute")
    def other_process(conn, cursor, statement, *_):
        if statement.strip().upper().startswith("CREATE TABLE BRAND_NEW") and not raced:
            raced.append(True)
            with sqlite3.connect(tmp_path / "fallback.db") as other:
                other.execute("CREATE TABLE brand_new (id INTEGER PRIMARY KEY, tag VARCHAR)")

    prepare_sqlite_fallback(engine, md)

    assert raced
    assert {i["name"] for i in inspect(engine).get_indexes("brand_new")} == {"ix_brand_new_tag"}
    engine.dispose()


# Startup wiring in backend/main.py (AC-3, AC-4, AC-6) ----------------------

class _StopStartup(Exception):
    """Raised by a stand in for the first step after the schema work."""


@pytest.fixture
def startup(monkeypatch):
    """Run the real on_startup up to the step after the schema work, then stop."""
    import backend.main as main
    from backend.database import db

    calls = []

    def fake_prepare(engine, metadata=None):
        calls.append((engine, metadata))

    def stop_here():
        raise _StopStartup

    monkeypatch.setattr(sync, "prepare_sqlite_fallback", fake_prepare)
    monkeypatch.setattr(main, "install_access_log_filter", stop_here)

    def run(provider):
        monkeypatch.setattr(db, "provider", provider)
        with pytest.raises(_StopStartup):
            main.on_startup()
        return calls

    return run


def test_json_startup_prepares_the_sqlite_fallback_with_the_model(startup):
    from backend.database.db import engine

    calls = startup("json")

    assert calls == [(engine, Base.metadata)]


def test_postgres_startup_leaves_the_schema_to_alembic(startup):
    assert startup("postgres") == []


def test_schema_sync_error_stops_startup(monkeypatch):
    import backend.main as main
    from backend.database import db

    def refuse(engine, metadata=None):
        raise SchemaSyncError("projects.must: Cannot add a NOT NULL column")

    monkeypatch.setattr(db, "provider", "json")
    monkeypatch.setattr(sync, "prepare_sqlite_fallback", refuse)

    with pytest.raises(SchemaSyncError, match="projects.must"):
        main.on_startup()


# More edges of the step ----------------------------------------------------

def test_backup_name_carries_a_utc_stamp(tmp_path):
    import re

    engine = _file_engine(tmp_path)
    _two_column_live(engine)
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String),
          Column("first", String))

    sync_sqlite_schema(engine, md)

    [backup] = _backups(tmp_path)
    assert re.fullmatch(r"fallback\.db\.bak-\d{8}T\d{6}Z", backup.name)
    engine.dispose()


def test_in_memory_database_is_synced_without_a_backup(tmp_path):
    from sqlalchemy.pool import StaticPool

    engine = create_engine("sqlite://", poolclass=StaticPool)
    _two_column_live(engine)
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String),
          Column("first", String))

    sync_sqlite_schema(engine, md)

    assert "first" in _live_columns(engine, "things")
    assert list(tmp_path.iterdir()) == []


def test_live_column_names_are_matched_without_case(tmp_path, caplog):
    engine = _file_engine(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE things (ID INTEGER PRIMARY KEY, Name VARCHAR)"))
    md = MetaData()
    Table("things", md, Column("id", Integer, primary_key=True), Column("name", String))

    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        sync_sqlite_schema(engine, md)

    assert [r for r in caplog.records if r.name == LOGGER] == []
    assert _backups(tmp_path) == []
    engine.dispose()


def test_skipped_unique_index_costs_no_backup(tmp_path):
    """Only a unique index the rows break is missing: nothing changes, so no
    copy is made, and restarts don't pile up backups."""
    engine = _file_engine(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, owner VARCHAR, url VARCHAR, tag VARCHAR)"))
        conn.execute(text("CREATE INDEX ix_items_tag ON items (tag)"))
        conn.execute(text("INSERT INTO items (owner, url) VALUES ('a', 'u'), ('a', 'u')"))

    sync_sqlite_schema(engine, _indexed_metadata())
    sync_sqlite_schema(engine, _indexed_metadata())

    assert _backups(tmp_path) == []
    engine.dispose()


def test_index_failing_for_another_reason_stops_startup(tmp_path):
    from sqlalchemy import func

    engine = _file_engine(tmp_path)
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, tag VARCHAR)"))
    md = MetaData()
    t = Table("items", md, Column("id", Integer, primary_key=True), Column("tag", String))
    Index("ix_items_bad", func.no_such_function(t.c.tag))

    with pytest.raises(SchemaSyncError, match="ix_items_bad on items"):
        sync_sqlite_schema(engine, md)
    engine.dispose()


def test_nullable_and_constant_default_model_columns_are_addable():
    projects = Base.metadata.tables["projects"]

    assert addable_problem(projects, projects.c.visual_mask_selectors) is None
    assert addable_problem(projects, projects.c.bug_auto_submit_min_confidence) is None
    assert addable_problem(projects, projects.c.rag_dataset_id) is None


# Table creation inside prepare_sqlite_fallback (AC-4) ----------------------

class _FailingMetadata:
    def __init__(self, message):
        self.message = message
        self.calls = 0

    def create_all(self, engine):
        from sqlalchemy.exc import OperationalError

        self.calls += 1
        raise OperationalError("CREATE TABLE things", {}, sqlite3.OperationalError(self.message))


def test_table_creation_does_not_retry_a_real_error():
    md = _FailingMetadata("disk I/O error")

    with pytest.raises(Exception, match="disk I/O error"):
        sync._create_missing_tables(None, md)
    assert md.calls == 1


def test_table_creation_gives_up_after_its_attempts():
    md = _FailingMetadata("table things already exists")

    with pytest.raises(Exception, match="already exists"):
        sync._create_missing_tables(None, md, attempts=3)
    assert md.calls == 3


# Command line (AC-7) -------------------------------------------------------

def _run_cli(*args):
    import subprocess
    import sys
    from pathlib import Path

    repo = Path(sync.__file__).resolve().parents[2]
    return subprocess.run([sys.executable, "-m", "backend.database.sqlite_schema_sync", *args],
                          cwd=repo, capture_output=True, text=True, timeout=120)


def test_write_baseline_command_leaves_the_committed_baseline_alone():
    before = sync.BASELINE_PATH.read_bytes()

    try:
        result = _run_cli("--write-baseline")
        after = sync.BASELINE_PATH.read_bytes()
    finally:
        # A missing table must fail the lint test, not get written in silently here.
        sync.BASELINE_PATH.write_bytes(before)

    assert result.returncode == 0, result.stderr
    assert "Added 0 table(s)" in result.stdout
    assert after == before


def test_command_without_a_flag_prints_help_and_fails():
    result = _run_cli()

    assert result.returncode == 1
    assert "--write-baseline" in result.stdout
