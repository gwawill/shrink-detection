"""Tests for the fake data generator (T02: FR-1, NFR-4, SC-1)."""

import hashlib
from dataclasses import replace

import pytest
from replay import count_gaps

from shrink.generator import GeneratorConfig, generate, write_dataset
from shrink.generator.events import EVENT_TYPES

# An honest world (no planted shrink). Small enough to be fast, long enough to include two full
# counts (days 30 and 60).
SMALL = GeneratorConfig(
    seed=7,
    days=65,
    n_warehouses=3,
    n_products=15,
    spot_counts_per_warehouse=3,
    plant_shrink=False,
)


def file_hashes(paths: dict) -> dict[str, str]:
    return {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()}


@pytest.fixture(scope="module")
def small_dataset():
    return generate(SMALL)


def test_same_seed_gives_identical_files(tmp_path):
    first = write_dataset(generate(SMALL), tmp_path / "first")
    second = write_dataset(generate(SMALL), tmp_path / "second")
    assert file_hashes(first) == file_hashes(second)


def test_different_seed_gives_different_events():
    a = generate(SMALL).events
    b = generate(replace(SMALL, seed=8)).events
    assert not a.equals(b)


def test_default_world_has_the_planned_size():
    world = generate(replace(GeneratorConfig(), days=1)).world
    assert len(world.warehouses) == 5
    assert len(world.products) == 200
    assert len(world.employees) == 40
    assert set(world.employees["shift"]) == {"day", "evening", "night"}


def test_every_event_type_appears(small_dataset):
    assert set(small_dataset.events["event_type"]) == set(EVENT_TYPES)


def test_every_pair_starts_with_an_opening_count(small_dataset):
    first = (
        small_dataset.events.sort_values("event_id").groupby(["warehouse_id", "product_id"]).head(1)
    )
    assert (first["event_type"] == "counted").all()
    assert len(first) == SMALL.n_warehouses * SMALL.n_products


def test_quantities_have_the_right_sign(small_dataset):
    events = small_dataset.events
    adjusted = events["event_type"] == "adjusted"
    counted = events["event_type"] == "counted"
    assert (events.loc[adjusted, "quantity"] < 0).all()
    assert (events.loc[counted, "quantity"] >= 0).all()
    assert (events.loc[~adjusted & ~counted, "quantity"] > 0).all()


def test_transfers_arrive_with_the_same_quantity(small_dataset):
    events = small_dataset.events
    out = events[events["event_type"] == "transferred_out"].set_index("transfer_id")["quantity"]
    arrived = events[events["event_type"] == "transferred_in"].set_index("transfer_id")["quantity"]
    assert len(arrived) > 0
    assert (out.loc[arrived.index] == arrived).all()


def test_without_noise_expected_stock_matches_every_count():
    dataset = generate(replace(SMALL, miscount_rate=0.0))
    gaps = count_gaps(dataset.events)
    assert len(gaps) > 0
    assert all(gap == 0 for gap in gaps)


def test_with_noise_gaps_stay_small_and_rare(small_dataset):
    # A miscount shows up as a gap at that count, and once more (reversed) at the next count of
    # the same product, because the books were reset to the wrong number. So each miscount can
    # cause at most two gaps, and two errors can add up to at most twice the largest error.
    gaps = count_gaps(small_dataset.events)
    nonzero = [gap for gap in gaps if gap != 0]
    assert small_dataset.stats.miscounts > 0
    assert len(nonzero) <= 2 * small_dataset.stats.miscounts
    assert all(abs(gap) <= 2 * SMALL.max_miscount for gap in nonzero)


def test_the_planted_loss_is_a_believable_share_of_what_ships_out(full):
    """SC-32 (T69): quiet scenarios put the planted loss at a fraction of a percent of the
    value shipped out, well below the old loud scenarios' 0.4%."""
    from shrink.generator.__main__ import planted_loss_share

    share = planted_loss_share(full)
    assert share["hidden"] > 0 and share["shipped_out"] > 1_000_000
    assert 0.0005 < share["public_share"] < share["total_share"] < 0.005
