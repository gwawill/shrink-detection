"""Connect to the Supabase Postgres database."""

import os

from sqlalchemy import Engine, create_engine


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


def make_engine(url: str | None = None) -> Engine:
    """`pool_pre_ping` checks a connection still works before using it (Supabase closes idle
    ones)."""
    return create_engine(normalise_url(url) if url else database_url(), pool_pre_ping=True)
