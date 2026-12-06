"""Bring the SQLite fallback schema up to the model at startup (spec 0019).

With the JSON provider the SQL tables live in `local_fallback.db`, built by
`create_all`. That call never adds a column to a table that already exists,
so an older file falls behind the model. `sync_sqlite_schema` adds the missing
columns and indexes after `create_all`, keeping all data.

It only ever adds: it never drops, renames or retypes a column, and never
deletes a row. Whether SQLite can add a column is decided by SQLite itself in
`addable_problem`, which the startup step and the baseline lint test share.

`python -m backend.database.sqlite_schema_sync --write-baseline` adds new
model tables to `sqlite_schema_baseline.json` and leaves listed tables alone.
"""
from __future__ import annotations

import argparse
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import MetaData, inspect
from sqlalchemy.dialects import sqlite as sqlite_dialect
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, OperationalError, SQLAlchemyError
from sqlalchemy.schema import Column, CreateColumn, CreateIndex, Index, Table

logger = logging.getLogger("backend.database.sqlite_schema_sync")

BASELINE_PATH = Path(__file__).with_name("sqlite_schema_baseline.json")
BUSY_TIMEOUT_MS = 30000
FIX_HINT = "make it nullable or give it a constant server_default"

_SQLITE = sqlite_dialect.dialect()


class SchemaSyncError(RuntimeError):
    """The SQLite fallback could not be brought up to the model; startup stops."""


def _model_metadata() -> MetaData:
    import backend.database.db_models  # noqa: F401  registers every model table
    from backend.database.db import Base

    return Base.metadata


def _column_ddl(column: Column, dialect) -> str:
    return str(CreateColumn(column).compile(dialect=dialect)).strip()


def _in_unique_constraint(table: Table, column: Column) -> bool:
    from sqlalchemy import UniqueConstraint

    if column.unique:
        return True
    return any(
        isinstance(constraint, UniqueConstraint) and column.name in constraint.columns
        for constraint in table.constraints
    )


def addable_problem(table: Table, column: Column) -> str | None:
    """Why SQLite would refuse to add `column` to an existing `table`, or None.

    Builds the table without this column in a scratch in memory database,
    inserts one row, and runs the real `ALTER TABLE ... ADD COLUMN`. SQLite's
    error message is the answer. Primary key and unique columns are refused up
    front, because SQLAlchemy emits those constraints at table level, so the
    column DDL alone would add the column without them.
    """
    if column.primary_key:
        return "Cannot add a PRIMARY KEY column"
    if _in_unique_constraint(table, column):
        return "Cannot add a UNIQUE column"

    quote = _SQLITE.identifier_preparer.quote
    others = [c for c in table.columns if c.name != column.name]
    parts = [_column_ddl(c, _SQLITE) for c in others]
    pk = [quote(c.name) for c in others if c.primary_key]
    if pk:
        parts.append(f"PRIMARY KEY ({', '.join(pk)})")
    name = quote(table.name)

    scratch = sqlite3.connect(":memory:")
    try:
        scratch.execute(f"CREATE TABLE {name} ({', '.join(parts)})")
        required = [c for c in others if not c.nullable and c.server_default is None]
        if required:
            cols = ", ".join(quote(c.name) for c in required)
            marks = ", ".join("1" for _ in required)
            scratch.execute(f"INSERT INTO {name} ({cols}) VALUES ({marks})")
        else:
            scratch.execute(f"INSERT INTO {name} DEFAULT VALUES")
        scratch.execute(f"ALTER TABLE {name} ADD COLUMN {_column_ddl(column, _SQLITE)}")
    except sqlite3.Error as exc:
        return str(exc)
    finally:
        scratch.close()
    return None


def _database_path(engine: Engine) -> Path | None:
    database = engine.url.database
    if not database or database == ":memory:" or database.startswith("file:"):
        return None
    return Path(database)


def _backup(engine: Engine) -> Path | None:
    """Copy the database file next to itself before the first change."""
    source = _database_path(engine)
    if source is None or not source.exists():
        return None
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = source.with_name(f"{source.name}.bak-{stamp}")
    n = 1
    while target.exists():
        target = source.with_name(f"{source.name}.bak-{stamp}-{n}")
        n += 1
    src = sqlite3.connect(str(source), timeout=BUSY_TIMEOUT_MS / 1000)
    dst = sqlite3.connect(str(target))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    logger.info("backed up %s to %s", source, target)
    return target


def _missing_columns(engine: Engine, metadata: MetaData) -> list[tuple[Table, Column]]:
    insp = inspect(engine)
    live_tables = set(insp.get_table_names())
    missing = []
    for table in metadata.sorted_tables:
        if table.name not in live_tables:
            continue
        live = {c["name"].lower() for c in insp.get_columns(table.name)}
        missing.extend((table, c) for c in table.columns if c.name.lower() not in live)
    return missing


def _missing_indexes(engine: Engine, metadata: MetaData) -> list[tuple[Table, Index]]:
    with engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT name, type FROM sqlite_master").all()
    live_tables = {name for name, kind in rows if kind == "table"}
    live_indexes = {name.lower() for name, kind in rows if kind == "index" and name}
    missing = []
    for table in metadata.sorted_tables:
        if table.name not in live_tables:
            continue
        for index in sorted(table.indexes, key=lambda i: i.name or ""):
            if index.name and index.name.lower() not in live_indexes:
                missing.append((table, index))
    return missing


def _is_duplicate_column(exc: SQLAlchemyError) -> bool:
    return "duplicate column name" in str(getattr(exc, "orig", exc)).lower()


def _is_unique_failure(exc: SQLAlchemyError, index: Index) -> bool:
    return (
        index.unique
        and isinstance(exc, IntegrityError)
        and "unique constraint failed" in str(exc.orig).lower()
    )


def _add_columns(engine: Engine, missing: list[tuple[Table, Column]]) -> None:
    """Add every missing column in one explicit transaction, or none of them."""
    quote = engine.dialect.identifier_preparer.quote
    added: list[str] = []
    with engine.connect() as conn:
        previous = conn.exec_driver_sql("PRAGMA busy_timeout").scalar()
        conn.exec_driver_sql(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        try:
            # pysqlite never opens a transaction before DDL on its own, so
            # without this BEGIN each ALTER commits at once.
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            for table, column in missing:
                ddl = _column_ddl(column, engine.dialect)
                try:
                    conn.exec_driver_sql(f"ALTER TABLE {quote(table.name)} ADD COLUMN {ddl}")
                except SQLAlchemyError as exc:
                    if _is_duplicate_column(exc):
                        logger.info("column %s.%s already present", table.name, column.name)
                        continue
                    conn.exec_driver_sql("ROLLBACK")
                    raise SchemaSyncError(
                        f"Could not add column {table.name}.{column.name}: "
                        f"{getattr(exc, 'orig', exc)}. No column was added."
                    ) from exc
                added.append(f"{table.name}.{column.name}")
            conn.exec_driver_sql("COMMIT")
        finally:
            conn.rollback()  # clears SQLAlchemy's own transaction state
            conn.exec_driver_sql(f"PRAGMA busy_timeout = {int(previous or 0)}")
            conn.commit()
    for name in added:
        logger.info("added column %s", name)


def _run_index_ddl(engine: Engine, ddl: str, keep: bool) -> None:
    with engine.connect() as conn:
        previous = conn.exec_driver_sql("PRAGMA busy_timeout").scalar()
        conn.exec_driver_sql(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
        try:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            try:
                conn.exec_driver_sql(ddl)
            except SQLAlchemyError:
                conn.exec_driver_sql("ROLLBACK")
                raise
            conn.exec_driver_sql("COMMIT" if keep else "ROLLBACK")
        finally:
            conn.rollback()
            conn.exec_driver_sql(f"PRAGMA busy_timeout = {int(previous or 0)}")
            conn.commit()


def _check_addable(engine: Engine, metadata: MetaData) -> list[tuple[Table, Column]]:
    """Return the missing columns, or raise `SchemaSyncError` if any can't be added."""
    missing_columns = _missing_columns(engine, metadata)
    problems = [
        (table, column, problem)
        for table, column in missing_columns
        if (problem := addable_problem(table, column)) is not None
    ]
    if problems:
        lines = "\n".join(
            f"  {table.name}.{column.name}: {problem}" for table, column, problem in problems
        )
        raise SchemaSyncError(
            "The SQLite fallback can't add these model columns to existing tables:\n"
            f"{lines}\nFor each, {FIX_HINT}. Nothing was changed."
        )
    return missing_columns


def _create_missing_tables(engine: Engine, metadata: MetaData, attempts: int = 5) -> None:
    """`create_all`, where a table or index another process created first counts as done.

    `create_all` checks for each table, then sends a plain `CREATE TABLE`, so a
    second process starting at the same moment can lose that race. Each
    `CREATE` commits on its own in SQLite, so running it again picks up where
    the lost race stopped.
    """
    for attempt in range(attempts):
        try:
            metadata.create_all(engine)
            return
        except OperationalError as exc:
            if "already exists" not in str(exc.orig) or attempt == attempts - 1:
                raise


def prepare_sqlite_fallback(engine: Engine, metadata: MetaData | None = None) -> None:
    """Startup entry point for the JSON provider: create tables, then sync them.

    The column check runs before `create_all`, so a column SQLite can't add
    stops startup with the file exactly as it was.
    """
    metadata = metadata if metadata is not None else _model_metadata()
    if engine.dialect.name == "sqlite":
        _check_addable(engine, metadata)
    _create_missing_tables(engine, metadata)
    sync_sqlite_schema(engine, metadata)


def sync_sqlite_schema(engine: Engine, metadata: MetaData | None = None) -> None:
    """Add model columns and indexes missing from an existing SQLite database.

    Run after `create_all` (`prepare_sqlite_fallback` does both). Does nothing
    on a non SQLite engine. Raises `SchemaSyncError` before any change when a
    missing column can't be added, and after a rollback when adding columns fails.
    """
    if engine.dialect.name != "sqlite":
        return
    metadata = metadata if metadata is not None else _model_metadata()

    missing_columns = _check_addable(engine, metadata)
    backed_up = False

    def ensure_backup() -> None:
        nonlocal backed_up
        if not backed_up:
            _backup(engine)
            backed_up = True

    if missing_columns:
        ensure_backup()
        _add_columns(engine, missing_columns)

    for table, index in _missing_indexes(engine, metadata):
        ddl = str(CreateIndex(index, if_not_exists=True).compile(dialect=engine.dialect))
        try:
            if index.unique:
                # Trial run first, so rows that break the index cost no backup.
                _run_index_ddl(engine, ddl, keep=False)
            ensure_backup()
            _run_index_ddl(engine, ddl, keep=True)
        except SQLAlchemyError as exc:
            if _is_unique_failure(exc, index):
                logger.warning(
                    "skipped unique index %s on %s: existing rows break it (%s). "
                    "Fix the duplicate rows and restart to create it.",
                    index.name, table.name, exc.orig,
                )
                continue
            raise SchemaSyncError(
                f"Could not create index {index.name} on {table.name}: {getattr(exc, 'orig', exc)}"
            ) from exc
        logger.info("created index %s", index.name)


# Baseline (AC-7) -----------------------------------------------------------

def load_baseline(path: Path = BASELINE_PATH) -> dict[str, list[str]]:
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def write_baseline(metadata: MetaData | None = None, path: Path = BASELINE_PATH) -> list[str]:
    """Add model tables missing from the baseline; listed tables stay as they are."""
    metadata = metadata if metadata is not None else _model_metadata()
    baseline = load_baseline(path)
    added = []
    for name, table in metadata.tables.items():
        if name not in baseline:
            baseline[name] = sorted(c.name for c in table.columns)
            added.append(name)
    ordered = {name: baseline[name] for name in sorted(baseline)}
    path.write_text(json.dumps(ordered, indent=2) + "\n", encoding="utf-8")
    return sorted(added)


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write-baseline", action="store_true",
                        help="add new model tables to sqlite_schema_baseline.json")
    args = parser.parse_args(argv)
    if not args.write_baseline:
        parser.print_help()
        return 1
    added = write_baseline()
    print(f"Added {len(added)} table(s) to {BASELINE_PATH.name}: {', '.join(added) or 'none'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
