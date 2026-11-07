"""Tests for the Kafka message format, settings and producer bookkeeping (T13), without Kafka."""

import json
from datetime import datetime

import pandas as pd
import pytest

from shrink.streaming import settings
from shrink.streaming.messages import MESSAGE_FIELDS, from_message, to_message
from shrink.streaming.produce import read_position, state_file_for, write_position


def test_message_round_trip_keeps_every_field():
    event = {
        "event_id": "EV0428016",
        "event_time": pd.Timestamp("2025-06-30 06:12:09"),
        "event_type": "received",
        "warehouse_id": "W5",
        "product_id": "P042",
        "quantity": pd.Series([12]).iloc[0],  # a numpy number, as pandas gives it
        "employee_id": "EMP033",
        "shift": "day",
        "dock_id": "W5-D2",
        "transfer_id": None,
    }
    key, value = to_message(event)
    assert key == b"W5|P042"
    back = from_message(value)
    assert set(back) == set(MESSAGE_FIELDS)
    assert back["event_time"] == datetime(2025, 6, 30, 6, 12, 9)
    assert back["quantity"] == 12
    assert back["transfer_id"] is None


def test_missing_values_become_json_null():
    event = {field: None for field in MESSAGE_FIELDS}
    event.update(event_time=pd.Timestamp("2025-07-01"), warehouse_id="W1", product_id="P1")
    event["dock_id"] = float("nan")
    _, value = to_message(event)
    assert json.loads(value)["dock_id"] is None


def test_settings_say_what_is_missing(monkeypatch):
    monkeypatch.setattr(settings, "load_dotenv", lambda: None)
    for name in ("KAFKA_BOOTSTRAP_SERVERS", "KAFKA_USERNAME", "KAFKA_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(RuntimeError, match="KAFKA_BOOTSTRAP_SERVERS"):
        settings.kafka_settings()


def test_settings_need_the_ca_file(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "load_dotenv", lambda: None)
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "host:1234")
    monkeypatch.setenv("KAFKA_USERNAME", "user")
    monkeypatch.setenv("KAFKA_PASSWORD", "secret")
    monkeypatch.setenv("KAFKA_CA_FILE", str(tmp_path / "missing.pem"))
    with pytest.raises(RuntimeError, match="CA certificate"):
        settings.kafka_settings()

    ca = tmp_path / "ca.pem"
    ca.write_text("-----BEGIN CERTIFICATE-----\n")
    monkeypatch.setenv("KAFKA_CA_FILE", str(ca))
    built = settings.kafka_settings()
    assert built["security.protocol"] == "SASL_SSL"
    assert built["ssl.ca.location"] == str(ca)


def test_producer_remembers_where_it_stopped(tmp_path):
    source = tmp_path / "live_events.parquet"
    state = state_file_for(source)
    assert read_position(state) == 0
    write_position(state, 50)
    assert read_position(state) == 50
