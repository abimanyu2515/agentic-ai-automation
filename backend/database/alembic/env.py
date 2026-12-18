from logging.config import fileConfig

from sqlalchemy import pool, create_engine
from alembic import context

# Import our settings and base metadata
from backend.config.settings import get_settings
from backend.database.db import SQLITE_FALLBACK_URL, database_connection
from backend.database.db_models import Base

settings = get_settings()
configured_url = settings.repository.database_url
if settings.repository.provider == "json" or "sqlite" in configured_url:
    configured_url = SQLITE_FALLBACK_URL
db_url, connect_args = database_connection(configured_url)

config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = db_url
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    connectable = create_engine(db_url, connect_args=connect_args, poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
