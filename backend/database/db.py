from contextlib import contextmanager
import logging
import os
import ssl
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import URL, Engine, make_url
from sqlalchemy.exc import DBAPIError, InterfaceError, OperationalError
from sqlalchemy.orm import sessionmaker, declarative_base
from backend.config.settings import get_settings

logger = logging.getLogger("backend.database.db")

def resolve_postgres_driver(url: str) -> str:
    """Swap psycopg2 for the pure Python pg8000 driver when psycopg2 cannot load.

    psycopg2 ships a compiled DLL that Windows Smart App Control or WDAC can block.
    pg8000 has no native code, so it still works under those policies.

    An address with no driver, as the Supabase dashboard shows it, means psycopg2
    here. SQLAlchemy 2.1 would pick psycopg 3, which is not installed.
    """
    scheme, _, rest = url.partition("://")
    if scheme not in ("postgres", "postgresql", "postgresql+psycopg2"):
        return url
    url = f"postgresql+psycopg2://{rest}"
    try:
        import psycopg2  # noqa: F401
        return url
    except ImportError as exc:
        try:
            import pg8000  # noqa: F401
        except ImportError:
            raise ImportError(
                f"psycopg2 could not be loaded ({exc}). Install the pure Python driver "
                "with 'pip install pg8000' or set REPOSITORY_PROVIDER=json."
            ) from exc
        logger.warning("psycopg2 unavailable (%s); using pg8000 driver instead", exc)
        return "postgresql+pg8000://" + url.split("://", 1)[1]


CONNECT_TIMEOUT_SECONDS = 10
POOL_RECYCLE_SECONDS = 300
# Only the tests set this variable, to keep out of the developer's file.
SQLITE_FALLBACK_URL = os.environ.get("SQLITE_FALLBACK_URL") or "sqlite:///./backend/database/local_fallback.db"
_SUPABASE_DOMAINS = ("supabase.co", "supabase.com")
# The session pooler of the Free plan has few connections to share (spec 0026, AC-3).
SUPABASE_MAX_CONNECTIONS = 10


class DatabaseUnavailableError(RuntimeError):
    """The database did not answer at startup. The message names the host only."""


def is_supabase_url(url: str | URL) -> bool:
    host = (make_url(url).host or "").lower().rstrip(".")
    return any(host == domain or host.endswith(f".{domain}") for domain in _SUPABASE_DOMAINS)


def describe_database(url: str | URL) -> str:
    """Host and database name, for logs. Never the user, password, or options."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        return f"sqlite {parsed.database or 'in memory'}"
    return f"{parsed.host or 'localhost'}/{parsed.database or ''}"


def _pg8000_ssl_context(mode: str, root_cert: str | None) -> ssl.SSLContext | None:
    """What libpq does for this sslmode, for a driver that doesn't know the word."""
    if mode not in ("require", "verify-ca", "verify-full"):
        return None
    context = ssl.create_default_context(cafile=root_cert)
    if mode != "verify-full":
        context.check_hostname = False
    if mode == "require" and not root_cert:
        context.verify_mode = ssl.CERT_NONE
    return context


def database_connection(url: str) -> tuple[URL, dict]:
    """The address and `connect_args` for one database, for the app, Alembic,
    and the scripts alike (spec 0026). A Supabase address is always encrypted."""
    parsed = make_url(url)
    if parsed.get_backend_name() == "sqlite":
        return parsed, {"check_same_thread": False}
    if "@" in (parsed.host or ""):
        # Without this check, part of the password would count as the host and be logged.
        raise ValueError(
            "DATABASE_URL can't be read: percent encode special characters in the password (@ is %40)."
        )
    parsed = make_url(resolve_postgres_driver(parsed.render_as_string(hide_password=False)))
    if is_supabase_url(parsed) and parsed.query.get("sslmode") not in ("require", "verify-ca", "verify-full"):
        parsed = parsed.update_query_dict({"sslmode": "require"})
    if parsed.get_driver_name() != "pg8000":
        return parsed, {"connect_timeout": CONNECT_TIMEOUT_SECONDS}
    connect_args: dict = {"timeout": CONNECT_TIMEOUT_SECONDS}
    context = _pg8000_ssl_context(parsed.query.get("sslmode", ""), parsed.query.get("sslrootcert"))
    if context is not None:
        connect_args["ssl_context"] = context
    return parsed.difference_update_query(["sslmode", "sslrootcert", "connect_timeout"]), connect_args


settings = get_settings()
provider = settings.repository.provider

# The JSON provider keeps its SQL tables in a local SQLite file, so it needs no server.
db_url, _connect_args = database_connection(
    SQLITE_FALLBACK_URL if provider == "json" else settings.repository.database_url
)

engine_kwargs = {"connect_args": _connect_args}
if db_url.get_backend_name() != "sqlite":
    # SQLite does not support pool_size or max_overflow
    engine_kwargs.update({
        "pool_size": settings.repository.pool_size,
        "max_overflow": settings.repository.max_overflow,
        "pool_timeout": settings.repository.pool_timeout,
        "pool_pre_ping": True,
        "pool_recycle": POOL_RECYCLE_SECONDS,
    })
    _most = settings.repository.pool_size + settings.repository.max_overflow
    if is_supabase_url(db_url) and _most > SUPABASE_MAX_CONNECTIONS:
        logger.warning(
            "This process may open %s connections to Supabase. Set DB_POOL_SIZE=5 and DB_MAX_OVERFLOW=5.", _most
        )

logger.info("Initializing database engine: %s", describe_database(db_url))
engine = create_engine(db_url, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def enable_sqlite_foreign_keys(dbapi_connection, connection_record):
    """Enforce foreign key constraints, which SQLite leaves off."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        logger.info("SQLite foreign_keys PRAGMA enabled")
    except Exception as e:
        logger.warning(f"Failed to enable SQLite foreign keys: {e}")
    finally:
        cursor.close()


if db_url.get_backend_name() == "sqlite":
    event.listen(engine, "connect", enable_sqlite_foreign_keys)


@event.listens_for(Engine, "connect")
def end_connect_timeout(dbapi_connection, connection_record):
    """pg8000 leaves the connect timeout on its socket, where it would also cut
    off every slow query."""
    sock = getattr(dbapi_connection, "_usock", None)
    if sock is not None:
        sock.settimeout(None)


def is_connection_error(exc: BaseException | None) -> bool:
    """True when the database can't be reached: the connection was lost or
    refused. A failed query, constraint, or commit is not (spec 0026, AC-5)."""
    if not isinstance(exc, DBAPIError):
        return False
    if exc.connection_invalidated or isinstance(exc, InterfaceError):
        return True
    # SQLAlchemy has no statement for an error while connecting. An error that
    # the server sent for a commit has none either, but carries a SQLSTATE.
    return (
        isinstance(exc, OperationalError)
        and exc.statement is None
        and getattr(exc.orig, "pgcode", None) is None
    )


def check_database_connection(target: Engine | None = None) -> None:
    """Stop startup with a clear message when the database doesn't answer."""
    target = target or engine
    try:
        with target.connect() as connection:
            connection.execute(text("SELECT 1"))
    except DBAPIError as exc:
        reason = " ".join(str(exc.orig).split())
        if target.url.password:
            reason = reason.replace(str(target.url.password), "***")
        hint = (
            " A Supabase project on the Free plan pauses after about a week without activity:"
            " open it in the Supabase dashboard and restore it."
            if is_supabase_url(target.url) else ""
        )
        raise DatabaseUnavailableError(
            f"The database at {describe_database(target.url)} can't be reached, so the server did not start."
            f"{hint} Reason: {reason}"
        ) from None


# Declarative Base for models
Base = declarative_base()

@contextmanager
def get_db_session():
    """Context manager for managing database session lifecycle."""
    session = SessionLocal()
    try:
        yield session
    except Exception as e:
        logger.error(f"Database error occurred: {e}. Rolling back transaction.")
        session.rollback()
        raise
    finally:
        session.close()
