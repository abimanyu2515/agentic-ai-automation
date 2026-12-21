"""Spec 0026, tasks 1 to 4: the database connection, test isolation, the schema
tools, and the backup command. No test needs a PostgreSQL server or Supabase."""
import logging
import re
import ssl
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError, InterfaceError, OperationalError

from backend.database import db
from backend.scripts import backup_local_data, compare_schemas
from backend.tests.conftest import use_local_test_services

PASSWORD = "s3cret-Pa55"
POOLER = f"postgresql://postgres.ref:{PASSWORD}@aws-0-eu.pooler.supabase.com:5432/postgres"
LOCAL = f"postgresql+psycopg2://postgres:{PASSWORD}@localhost:5432/agentic_ai"


# ---------------------------------------------------------------- AC-20: tests stay local

def test_a_supabase_address_in_env_is_replaced():
    env = {"DATABASE_URL": POOLER, "REPOSITORY_PROVIDER": "postgres", "STORAGE_PROVIDER": "supabase",
           "SUPABASE_URL": "https://ref.supabase.co", "SUPABASE_SECRET_KEY": "key"}
    use_local_test_services(env)
    assert env["REPOSITORY_PROVIDER"] == "json" and env["STORAGE_PROVIDER"] == "local"
    assert "supabase" not in env["DATABASE_URL"]
    assert env["SUPABASE_URL"] == "" and env["SUPABASE_SECRET_KEY"] == ""


def test_a_local_test_database_is_used():
    env = {"TEST_DATABASE_URL": LOCAL, "DATABASE_URL": POOLER}
    use_local_test_services(env)
    assert env["DATABASE_URL"] == LOCAL and env["REPOSITORY_PROVIDER"] == "postgres"


def test_a_supabase_test_database_is_refused_without_the_password():
    with pytest.raises(ValueError, match="points at Supabase") as error:
        use_local_test_services({"TEST_DATABASE_URL": POOLER})
    assert PASSWORD not in str(error.value)


def test_this_run_does_not_use_supabase():
    assert not db.is_supabase_url(db.engine.url)


# ---------------------------------------------------------------- AC-1: the connection

@pytest.mark.parametrize("url, expected", [
    (POOLER, True),
    ("postgresql://u:p@db.ref.SUPABASE.co/postgres", True),
    (LOCAL, False),
    ("postgresql://u:p@notsupabase.com/x", False),
    ("postgresql://u:p@supabase.com.example.org/x", False),
    ("sqlite:///./x.db", False),
])
def test_supabase_is_known_by_its_host(url, expected):
    assert db.is_supabase_url(url) is expected


@pytest.fixture
def without_psycopg2(monkeypatch):
    monkeypatch.setattr(
        db, "resolve_postgres_driver", lambda url: "postgresql+pg8000://" + url.split("://", 1)[1]
    )


@pytest.mark.parametrize("suffix", ["", "?sslmode=require", "?sslmode=disable"])
def test_psycopg2_is_always_encrypted_on_supabase(monkeypatch, suffix):
    monkeypatch.setitem(sys.modules, "psycopg2", SimpleNamespace())
    url, connect_args = db.database_connection(POOLER + suffix)
    assert url.drivername == "postgresql+psycopg2"  # the dashboard's address names no driver
    assert url.query["sslmode"] == "require"
    assert connect_args == {"connect_timeout": 10}


@pytest.mark.parametrize("suffix", ["", "?sslmode=require"])
def test_pg8000_gets_an_ssl_context_instead_of_sslmode(without_psycopg2, suffix):
    url, connect_args = db.database_connection(POOLER + suffix)
    assert "sslmode" not in url.query
    assert url.password == PASSWORD
    assert isinstance(connect_args["ssl_context"], ssl.SSLContext)
    assert connect_args["timeout"] == 10


def test_pg8000_verify_full_checks_the_certificate(without_psycopg2):
    _, connect_args = db.database_connection(LOCAL + "?sslmode=verify-full")
    assert connect_args["ssl_context"].check_hostname
    assert connect_args["ssl_context"].verify_mode == ssl.CERT_REQUIRED


def test_a_local_database_needs_no_encryption(without_psycopg2):
    _, connect_args = db.database_connection(LOCAL)
    assert "ssl_context" not in connect_args


def test_the_connect_timeout_does_not_limit_queries():
    seen = []
    db.end_connect_timeout(SimpleNamespace(_usock=SimpleNamespace(settimeout=seen.append)), None)
    assert seen == [None]


# ---------------------------------------------------------------- AC-4: no secrets in logs

def test_the_log_name_holds_the_host_and_database_only():
    assert db.describe_database(POOLER) == "aws-0-eu.pooler.supabase.com/postgres"


def test_an_unencoded_password_is_refused_without_showing_it():
    with pytest.raises(ValueError, match="percent encode") as error:
        db.database_connection("postgresql://u:first@half-secret@host:5432/x")
    assert "secret" not in str(error.value)


# ---------------------------------------------------------------- AC-5: database not reachable

def _refused():
    return OperationalError(None, None, Exception("connection refused"))


@pytest.mark.parametrize("exc, expected", [
    (_refused(), True),
    (OperationalError("SELECT 1", {}, Exception("server closed"), connection_invalidated=True), True),
    (InterfaceError("SELECT 1", {}, Exception("network error")), True),
    (OperationalError("SELECT 1", {}, Exception("deadlock detected")), False),
    (OperationalError(None, None, type("E", (Exception,), {"pgcode": "40001"})()), False),
    (IntegrityError("INSERT", {}, Exception("duplicate")), False),
    (RuntimeError("x"), False),
])
def test_only_a_lost_or_refused_connection_counts_as_an_outage(exc, expected):
    assert db.is_connection_error(exc) is expected


def _app_failing_with(exc, sign_in):
    from backend.dependencies.auth_dependencies import get_db
    from backend.main import app

    headers = sign_in("Admin").headers

    def failing_db():
        raise exc

    previous = app.dependency_overrides[get_db]
    app.dependency_overrides[get_db] = failing_db
    try:
        return TestClient(app, raise_server_exceptions=False).get("/api/v1/settings/storage", headers=headers)
    finally:
        app.dependency_overrides[get_db] = previous


def test_a_lost_connection_answers_503(sign_in, caplog):
    with caplog.at_level(logging.WARNING):
        response = _app_failing_with(
            OperationalError(None, None, Exception(f"refused {PASSWORD}")), sign_in
        )
    assert response.status_code == 503
    assert response.headers["Retry-After"] == "5"
    assert PASSWORD not in response.text and PASSWORD not in caplog.text


def test_another_database_error_stays_500(sign_in):
    response = _app_failing_with(IntegrityError("INSERT", {}, Exception("duplicate")), sign_in)
    assert response.status_code == 500


class _DeadEngine:
    def __init__(self, url):
        self.url = db.make_url(url)

    def connect(self):
        raise OperationalError(None, None, Exception(f"could not connect, password {PASSWORD}"))


def test_startup_stops_with_a_message_about_a_paused_project():
    with pytest.raises(db.DatabaseUnavailableError) as error:
        db.check_database_connection(_DeadEngine(POOLER))
    message = str(error.value)
    assert "pooler.supabase.com/postgres" in message and "pauses" in message
    assert PASSWORD not in message


def test_the_startup_message_for_a_local_database_does_not_mention_supabase():
    with pytest.raises(db.DatabaseUnavailableError) as error:
        db.check_database_connection(_DeadEngine(LOCAL))
    assert "Supabase" not in str(error.value)


def test_startup_passes_when_the_database_answers():
    db.check_database_connection(create_engine("sqlite://"))


# ---------------------------------------------------------------- the storage route

@pytest.mark.parametrize("role, status", [
    ("Superadmin", 200), ("Admin", 200), ("Project Manager", 403), ("Tester", 403), ("Stakeholder", 403),
])
def test_only_admins_read_the_storage_route(sign_in, role, status):
    from backend.main import app

    response = TestClient(app).get("/api/v1/settings/storage", headers=sign_in(role).headers)
    assert response.status_code == status
    if status == 200:
        answer = response.json()
        assert (answer["provider"], answer["database"]) == ("local", "local")
        assert set(answer) == {
            "provider", "database", "used_bytes", "quota_bytes", "pending", "failed",
            "last_cleanup_at", "last_cleanup_error",
        }


# ---------------------------------------------------------------- AC-6: row level security

VERSIONS = Path(db.__file__).parent / "alembic" / "versions"
# The last revision from before this rule. Supabase got those tables with it already on.
LAST_REVISION_BEFORE_RLS = "c5d8f2a1b746"
_CREATED = re.compile(
    r"""op\.create_table\(\s*["'](\w+)["']|create\s+table\s+(?:if\s+not\s+exists\s+)?(?:public\.)?["]?(\w+)""",
    re.IGNORECASE,
)


def tables_without_row_security(source: str) -> set[str]:
    created = {first or second for first, second in _CREATED.findall(source)}
    secured = {name.lower() for name in re.findall(
        r"alter\s+table\s+(?:public\.)?\"?(\w+)\"?\s+enable\s+row\s+level\s+security", source, re.IGNORECASE
    )}
    return {table for table in created if table.lower() not in secured}


def test_every_new_migration_secures_the_tables_it_creates():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(VERSIONS.parent))
    script = ScriptDirectory.from_config(config)
    older = {revision.revision for revision in script.iterate_revisions(LAST_REVISION_BEFORE_RLS, "base")}
    newer = [revision for revision in script.walk_revisions() if revision.revision not in older]
    assert newer
    for revision in newer:
        missing = tables_without_row_security(Path(revision.path).read_text(encoding="utf-8"))
        assert not missing, (
            f"{Path(revision.path).name} creates {sorted(missing)} without row level security. "
            'Add op.execute("ALTER TABLE <name> ENABLE ROW LEVEL SECURITY") after create_table.'
        )


@pytest.mark.parametrize("source", [
    'op.create_table(\n    "things",\n    sa.Column("id"))',
    'op.execute("CREATE TABLE IF NOT EXISTS public.things (id int)")',
])
def test_the_scan_finds_an_open_table(source):
    assert tables_without_row_security(source) == {"things"}
    assert not tables_without_row_security(source + '\nop.execute("ALTER TABLE things ENABLE ROW LEVEL SECURITY")')


# ---------------------------------------------------------------- AC-2: the schema comparison

def _schema(**changes):
    schema = {
        "revision": {"alembic_version": "abc"}, "table": {"users": "table"},
        "column": {"users.id": "uuid NOT NULL"}, "index": {}, "constraint": {},
    }
    return schema | changes


def test_equal_schemas_have_no_differences():
    assert compare_schemas.compare(_schema(), _schema()) == []


def test_each_kind_of_difference_is_one_line():
    target = _schema(
        revision={"alembic_version": "old"},
        column={"users.id": "uuid", "users.extra": "text"},
    )
    assert compare_schemas.compare(_schema(), target) == [
        "revision alembic_version: reference has [abc], target has [old]",
        "column users.extra: only in the target",
        "column users.id: reference has [uuid NOT NULL], target has [uuid]",
    ]


def test_a_missing_table_does_not_list_its_columns():
    assert compare_schemas.compare(_schema(), _schema(table={}, column={})) == [
        "table users: missing in the target"
    ]


# ---------------------------------------------------------------- AC-21: the backup command

@pytest.fixture
def old_data(tmp_path, monkeypatch):
    for name in (
        "frontend/artifacts/run-1/test.webm", "frontend/artifacts/visual/a.png",
        "frontend/artifacts/sessions/p.json", "frontend/public/artifacts/run-2/shot.png",
        "data/reports/report_1.html", "data/professional_reports/junit_1.xml",
        "data/projects/p/upload.pdf", "backend/database/vault.json",
    ):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(name)
    monkeypatch.setattr(backup_local_data, "running_apps", lambda: [])
    return tmp_path


def _files(root):
    return {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}


def test_the_backup_moves_everything_and_deletes_nothing(old_data):
    before = _files(old_data)
    assert backup_local_data.main([], root=old_data) == 0
    stamp = next((old_data / "data" / "backups").iterdir())
    kept = {"frontend/artifacts/sessions/p.json", "data/projects/p/upload.pdf"}
    assert _files(stamp) == before - kept
    assert all((old_data / name).read_text() == name for name in kept)
    assert (old_data / "frontend/artifacts").is_dir()
    assert backup_local_data.main([], root=old_data) == 0  # nothing left, no second folder
    assert len(list((old_data / "data" / "backups").iterdir())) == 1


def test_a_dry_run_moves_nothing(old_data):
    before = _files(old_data)
    assert backup_local_data.main(["--dry-run"], root=old_data) == 0
    assert _files(old_data) == before


def test_the_backup_refuses_while_the_app_runs(old_data, monkeypatch):
    monkeypatch.setattr(backup_local_data, "running_apps", lambda: ["the backend (port 8000)"])
    before = _files(old_data)
    assert backup_local_data.main([], root=old_data) == 1
    assert _files(old_data) == before


# ---------------------------------------------------------------- tests stay off the local data files

def test_default_stores_use_the_temporary_folder():
    from backend.repository import healing_digest_repository, project_repository
    from backend.services import vault_service

    local_data = Path(project_repository.__file__).parent.parent / "database"
    paths = [
        project_repository.JSONProjectRepository().file_path,
        healing_digest_repository.JsonHealingDigestStore().path,
        vault_service.VaultService().vault_path,
    ]
    assert [path for path in paths if path.parent == local_data] == []
