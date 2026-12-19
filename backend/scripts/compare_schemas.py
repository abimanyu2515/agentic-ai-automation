"""Compare the schema of two PostgreSQL databases. Reads only, changes nothing.

Use it after moving to Supabase (spec 0026). Make an empty local database, fill it
with `python create_fresh_db.py` (DATABASE_URL set to it), then compare it with the
one the app uses. `alembic upgrade head` can't fill an empty database: an old
migration expects a column that none adds.

    $env:SCHEMA_REFERENCE_URL = "postgresql://postgres:...@localhost:5432/schema_check"
    python -m backend.scripts.compare_schemas

The other side is DATABASE_URL. Both are read from the environment or .env, so no
password appears in the command. Exits 0 when the schemas match, 1 when they
differ, and 2 when they can't be compared. It looks at the `public` schema and
ignores row level security and column order.
"""
from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import DBAPIError
from sqlalchemy.pool import NullPool

from backend.database.db import database_connection, describe_database

# PostgreSQL prints every definition itself, so both sides are written the same way.
_COLUMNS = """
SELECT c.relname || '.' || a.attname,
       format_type(a.atttypid, a.atttypmod)
       || CASE WHEN a.attnotnull THEN ' NOT NULL' ELSE '' END
       || coalesce(' DEFAULT ' || pg_get_expr(d.adbin, d.adrelid), '')
FROM pg_attribute a
JOIN pg_class c ON c.oid = a.attrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum
WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped
"""
_INDEXES = """
SELECT c.relname || '.' || i.relname, pg_get_indexdef(x.indexrelid)
FROM pg_index x
JOIN pg_class i ON i.oid = x.indexrelid
JOIN pg_class c ON c.oid = x.indrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public'
"""
# PostgreSQL 18 also lists NOT NULL as constraints ('n'). The columns cover those.
_CONSTRAINTS = """
SELECT c.relname || '.' || k.conname, pg_get_constraintdef(k.oid)
FROM pg_constraint k
JOIN pg_class c ON c.oid = k.conrelid
JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND k.contype <> 'n'
"""
_TABLES = "SELECT tablename, 'table' FROM pg_tables WHERE schemaname = 'public'"
_PARTS = {"table": _TABLES, "column": _COLUMNS, "index": _INDEXES, "constraint": _CONSTRAINTS}

Schema = dict[str, dict[str, str]]


def read_schema(connection: Connection) -> Schema:
    """Every table, column, index, and constraint of `public`, by name."""
    connection.execute(text("SET TRANSACTION READ ONLY"))
    # Decides whether a definition names its schema, so it must match on both sides.
    connection.execute(text("SET LOCAL search_path = public"))
    schema = {part: {name: definition for name, definition in connection.execute(text(sql))}
              for part, sql in _PARTS.items()}
    revisions = []
    if "alembic_version" in schema["table"]:
        revisions = sorted(connection.execute(text("SELECT version_num FROM alembic_version")).scalars())
    schema["revision"] = {"alembic_version": ", ".join(revisions) or "none"}
    return schema


def compare(reference: Schema, target: Schema) -> list[str]:
    """One line per difference, or an empty list."""
    differences = []
    for part in ("revision", *_PARTS):
        left, right = reference[part], target[part]
        for name in sorted(left.keys() | right.keys()):
            table = name.split(".")[0]
            if part in ("column", "index", "constraint") and (
                (table in reference["table"]) != (table in target["table"])
            ):
                continue  # the missing table is already one line
            if name not in right:
                differences.append(f"{part} {name}: missing in the target")
            elif name not in left:
                differences.append(f"{part} {name}: only in the target")
            elif left[name] != right[name]:
                differences.append(f"{part} {name}: reference has [{left[name]}], target has [{right[name]}]")
    return differences


def _load(url: str) -> Schema:
    parsed, connect_args = database_connection(url)
    engine = create_engine(parsed, connect_args=connect_args, poolclass=NullPool)
    try:
        with engine.connect() as connection:
            return read_schema(connection)
    finally:
        engine.dispose()


def main() -> int:
    from backend.config.settings import get_settings  # also loads .env

    target_url = get_settings().repository.database_url
    reference_url = os.environ.get("SCHEMA_REFERENCE_URL", "").strip()
    if not reference_url:
        print("Set SCHEMA_REFERENCE_URL to a fresh local database at the Alembic head.")
        return 2
    loaded = []
    for label, url in (("Reference", reference_url), ("Target", target_url)):
        name = describe_database(url)
        print(f"{label}: {name}")
        try:
            loaded.append(_load(url))
        except DBAPIError as exc:
            print(f"Could not read {name}: {type(exc.orig).__name__}")
            return 2
    if not loaded[0]["table"]:
        print("The reference database has no tables. Fill it with `python create_fresh_db.py` first.")
        return 2
    differences = compare(*loaded)
    for line in differences:
        print(f"  {line}")
    print(f"{len(differences)} difference(s)." if differences else "The schemas match.")
    return 1 if differences else 0


if __name__ == "__main__":
    sys.exit(main())
