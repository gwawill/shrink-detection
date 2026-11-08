"""Tests for live scoring, the starting snapshot and the Databricks Kafka options (T14)."""

from datetime import UTC, datetime, timedelta

import numpy as np
import pandas as pd
import pytest
from positions import positions_for

from shrink.generator import GeneratorConfig, generate
from shrink.pipeline.features import FEATURES, serving_snapshot
from shrink.pipeline.kafka import kafka_options
from shrink.streaming.live_scoring import ALERT_THRESHOLD, LiveScorer


class FakeModel:
    """Risk grows with units missing in the last 30 days: 10 or more missing means risk 1.0."""

    def predict_proba(self, rows: pd.DataFrame) -> np.ndarray:
        risk = np.clip(rows["short_units_30d"].to_numpy() / 10, 0, 1)
        return np.column_stack([1 - risk, risk])


def snapshot(short_units=0.0, book=20) -> pd.DataFrame:
    rows = []
    for product in ("P1", "P2"):
        row = {name: 0.0 for name in FEATURES}
        row.update(warehouse_id="W1", product_id=product, book_stock=book)
        rows.append(row)
    rows[0]["short_units_30d"] = short_units
    return pd.DataFrame(rows)


def event(kind, quantity, product="P1"):
    return {
        "event_id": "EV1",
        "event_time": datetime(2025, 6, 30, 9, 0),
        "event_type": kind,
        "warehouse_id": "W1",
        "product_id": product,
        "quantity": quantity,
    }


def test_movements_update_the_book_and_features():
    scorer = LiveScorer(FakeModel(), snapshot(), "1")
    scorer.process(event("sold", 3))
    scorer.process(event("received", 10))
    scorer.process(event("adjusted", -2))
    assert scorer.book[("W1", "P1")] == 20 - 3 + 10 - 2
    features = scorer.features[("W1", "P1")]
    assert features["sold_units_30d"] == 3
    assert features["received_units_30d"] == 10
    assert features["writeoff_units_30d"] == 2


def test_a_short_count_raises_the_risk_and_an_alert():
    scorer = LiveScorer(FakeModel(), snapshot(short_units=6), "1")
    result = scorer.process(event("counted", 15))  # book says 20, shelf has 15
    assert result.gap == 5
    assert scorer.features[("W1", "P1")]["short_units_30d"] == 11
    assert scorer.book[("W1", "P1")] == 15  # books corrected to the count
    assert result.risk_score == 1.0
    assert result.alert


def test_no_alert_when_the_product_is_low_risk():
    scorer = LiveScorer(FakeModel(), snapshot(short_units=0), "1")
    result = scorer.process(event("counted", 18))  # 2 missing: risk only 0.2
    assert result.gap == 2
    assert result.risk_score < ALERT_THRESHOLD
    assert not result.alert


def test_no_alert_for_ordinary_events_even_at_high_risk():
    scorer = LiveScorer(FakeModel(), snapshot(short_units=12), "1")
    result = scorer.process(event("sold", 1))
    assert result.risk_score == 1.0
    assert not result.alert


def test_a_shortfall_raises_the_whole_warehouse_feature():
    scorer = LiveScorer(FakeModel(), snapshot(), "1")
    scorer.process(event("counted", 16))  # 4 missing, spread over 2 products
    assert scorer.features[("W1", "P2")]["warehouse_short_per_product_90d"] == 2.0


def test_unknown_products_are_skipped_safely():
    scorer = LiveScorer(FakeModel(), snapshot(), "1")
    result = scorer.process(event("counted", 5, product="P999"))
    assert result.risk_score == 0.0
    assert not result.alert


def test_latency_is_measured_from_the_kafka_timestamp():
    scorer = LiveScorer(FakeModel(), snapshot(), "1")
    received = datetime.now(UTC) - timedelta(seconds=2)
    result = scorer.process(event("sold", 1), received)
    assert 2 <= result.latency_seconds < 5


def test_serving_snapshot_has_features_and_book_stock():
    dataset = generate(GeneratorConfig(seed=2, days=40, n_products=10))
    position = positions_for(dataset)
    snap = serving_snapshot(position)
    assert len(snap) == 5 * 10
    assert set(FEATURES) <= set(snap.columns)
    last = position[position["date"] == position["date"].max()]
    expected = last.set_index(["warehouse_id", "product_id"])["expected_end_of_day"]
    got = snap.set_index(["warehouse_id", "product_id"])["book_stock"]
    assert (got == expected.reindex(got.index)).all()


@pytest.mark.parametrize("key", ["kafka-username", "kafka-password"])
def test_kafka_options_use_the_secrets(key):
    secrets = {
        "kafka-bootstrap": "host:1",
        "kafka-username": "user",
        "kafka-password": "pw",
        "kafka-ca": "PEM",
    }
    options = kafka_options(secrets.__getitem__)
    assert options["kafka.bootstrap.servers"] == "host:1"
    assert options["kafka.ssl.truststore.certificates"] == "PEM"
    assert f'"{secrets[key]}"' in options["kafka.sasl.jaas.config"]
    assert options["subscribe"] == "stock-events"
