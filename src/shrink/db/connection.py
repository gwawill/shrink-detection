"""Connect to the Supabase Postgres database."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import Engine, create_engine, text

log = logging.getLogger(__name__)


def normalise_url(url: str) -> str:
    """Supabase shows URLs starting `postgresql://`; SQLAlchemy needs to be told to use the
    psycopg (version 3) driver, and Supabase requires an encrypted (SSL) connection."""
    url = url.strip()
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg://" + url[len(prefix) :]
    if "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    return url


def database_url() -> str:
    url = os.environ.get("SUPABASE_DB_URL", "").strip()
    if not url:
        raise RuntimeError("SUPABASE_DB_URL is not set. Fill it in .env (see README).")
    return normalise_url(url)


def make_engine(url: str | None = None, **options) -> Engine:
    """`pool_pre_ping` checks a connection still works before using it (Supabase closes idle
    ones). Other `options` go to SQLAlchemy, such as `pool_size` (G2)."""
    return create_engine(
        normalise_url(url) if url else database_url(), pool_pre_ping=True, **options
    )


def warm_up(engine: Engine, count: int) -> int:
    """Open `count` connections at once and put them back in the pool, so the first requests
    find them ready (G2). Opening one to Supabase takes about 2 seconds (5 to 7 for the very
    first), while reusing one takes 0.3. They are opened side by side, in threads, so warming
    8 takes about as long as warming 1. Returns how many opened; a failure is only logged,
    because the API still works without a warm pool, just more slowly at first.

    G2b: the check runs in autocommit mode, so no transaction stays open while the
    connections are held. Through Supabase's transaction pooler an open transaction keeps one
    of its few real database connections busy, and holding ten would starve everyone else."""
    reader = engine.execution_options(isolation_level="AUTOCOMMIT")

    def one(_):
        connection = reader.connect()
        connection.execute(text("select 1"))
        return connection

    opened = []
    with ThreadPoolExecutor(max_workers=count) as pool:
        for future in [pool.submit(one, i) for i in range(count)]:
            try:
                opened.append(future.result())
            except Exception as error:  # noqa: BLE001 - warming is a best effort
                log.warning("Could not warm a database connection: %s", error)
    # Hold them all until every one is open, so the pool ends up with `count` different
    # connections, not one connection reused `count` times.
    for connection in opened:
        connection.close()
    return len(opened)
