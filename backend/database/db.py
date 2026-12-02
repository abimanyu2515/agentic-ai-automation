from contextlib import contextmanager
import logging
from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker, declarative_base
from backend.config.settings import get_settings

logger = logging.getLogger("backend.database.db")

def resolve_postgres_driver(url: str) -> str:
    """Swap psycopg2 for the pure Python pg8000 driver when psycopg2 cannot load.

    psycopg2 ships a compiled DLL that Windows Smart App Control or WDAC can block.
    pg8000 has no native code, so it still works under those policies.
    """
    if not (url.startswith("postgresql+psycopg2://") or url.startswith("postgresql://")):
        return url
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


settings = get_settings()
provider = settings.repository.provider
db_url = settings.repository.database_url

if provider != "json":
    db_url = resolve_postgres_driver(db_url)

if provider == "json":
    # Fallback to a local SQLite database for DB dependencies to avoid connection failures
    db_url = "sqlite:///./backend/database/local_fallback.db"

# Set up engine arguments based on driver
engine_kwargs = {}
if "sqlite" in db_url:
    # SQLite does not support pool_size or max_overflow
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    engine_kwargs.update({
        "pool_size": settings.repository.pool_size,
        "max_overflow": settings.repository.max_overflow,
        "pool_timeout": settings.repository.pool_timeout,
        "pool_pre_ping": True
    })

logger.info(f"Initializing database engine with URL: {db_url}")
engine = create_engine(db_url, **engine_kwargs)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

# Enforce foreign key constraints dynamically for SQLite
@event.listens_for(Engine, "connect")
def set_sqlite_pragma(dbapi_connection, connection_record):
    if "sqlite" in db_url:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys=ON")
            logger.info("SQLite foreign_keys PRAGMA enabled")
        except Exception as e:
            logger.warning(f"Failed to enable SQLite foreign keys: {e}")
        finally:
            cursor.close()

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
