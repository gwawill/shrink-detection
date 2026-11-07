"""How Alembic connects to the database when it runs a migration."""

from alembic import context
from dotenv import load_dotenv
from sqlalchemy import create_engine, pool

from shrink.db.connection import database_url, normalise_url
from shrink.db.models import Base

load_dotenv()
target_metadata = Base.metadata


def url() -> str:
    # A URL passed in the Alembic config (the tests do this) wins over the one in .env.
    configured = context.config.get_main_option("sqlalchemy.url")
    return normalise_url(configured) if configured else database_url()


def run_migrations_offline() -> None:
    """`--sql` mode: print the SQL instead of running it, without connecting."""
    context.configure(url=url(), target_metadata=target_metadata, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
