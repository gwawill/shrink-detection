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
    app = create_app(lambda: engine, lambda: None, warm_connections=3)
    with TestClient(app) as client:  # "with" runs the start-up code
        assert client.get("/health").status_code == 200
        app.state.warm_up.join(timeout=10)
    assert engine.pool.checkedin() == 3
