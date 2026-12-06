"""Tests for warming the connection pool when the API starts (G2)."""

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import QueuePool

from shrink.api.app import create_app
from shrink.db.connection import warm_up


def pooled_engine(tmp_path, size=3):
    # A database file, so several connections can really be open at once.
    return create_engine(
        f"sqlite:///{tmp_path / 'warm.db'}", poolclass=QueuePool, pool_size=size, max_overflow=0
    )


def test_warming_leaves_that_many_connections_ready_in_the_pool(tmp_path):
    engine = pooled_engine(tmp_path)
    assert warm_up(engine, 3) == 3
    assert engine.pool.checkedin() == 3  # three open connections, waiting to be used


def test_a_failure_is_only_logged(caplog):
    broken = create_engine("sqlite:///Z:/no/such/folder/x.db")
    assert warm_up(broken, 2) == 0
    assert "Could not warm" in caplog.text


def test_the_api_warms_its_pool_in_the_background_as_it_starts(tmp_path):
    engine = pooled_engine(tmp_path)
    app = create_app(lambda: engine, lambda: None, warm_pool=True)  # fills its pool of 3
    with TestClient(app) as client:  # "with" runs the start-up code
        assert client.get("/health").status_code == 200
        app.state.warm_up.join(timeout=10)
    assert engine.pool.checkedin() == 3


def test_the_api_uses_its_own_address_and_a_bigger_pool_through_the_transaction_pooler(
    monkeypatch,
):
    """G2b: with SUPABASE_API_DB_URL on port 6543 the API keeps 10 connections open."""
    from shrink.api.app import _engine

    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://u:p@db.example.com:5432/postgres")
    monkeypatch.setenv("SUPABASE_API_DB_URL", "postgresql://u:p@db.example.com:6543/postgres")
    engine = _engine.__wrapped__()  # the function itself, not its remembered answer
    assert engine.url.port == 6543
    assert engine.pool.size() == 10


def test_without_its_own_address_the_api_keeps_the_session_pooler_and_5(monkeypatch):
    from shrink.api.app import _engine

    monkeypatch.setenv("SUPABASE_DB_URL", "postgresql://u:p@db.example.com:5432/postgres")
    monkeypatch.setenv("SUPABASE_API_DB_URL", "")
    engine = _engine.__wrapped__()
    assert engine.url.port == 5432
    assert engine.pool.size() == 5
