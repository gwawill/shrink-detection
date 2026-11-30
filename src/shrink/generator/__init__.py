"""Fake data generator for the shrink PoC (FR-1).

Use `generate()` to build everything in memory, and `write_dataset()` to save it as Parquet.
From the command line: `uv run python -m shrink.generator --help`.
"""

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
from faker import Faker

from shrink.brand import NEUTRAL, Brand
from shrink.generator.config import GeneratorConfig
from shrink.generator.delivery import deliver
from shrink.generator.events import SimulationStats, simulate_events
from shrink.generator.foot_traffic import build_foot_traffic
from shrink.generator.world import World, build_world

__all__ = ["Dataset", "GeneratorConfig", "generate", "write_dataset"]


@dataclass(frozen=True)
class Dataset:
    config: GeneratorConfig
    world: World
    events: pd.DataFrame  # the clean truth: every real history event exactly once
    delivered_events: pd.DataFrame  # what the source system "sends": with duplicates and junk
    live_events: pd.DataFrame  # the days after the history, streamed through Kafka (T13)
    stats: SimulationStats
    answer_key: dict | None  # None when no shrink was planted
    hidden_key: dict | None  # the secret S5 answer key (T30); None unless plant_hidden
    quality_key: dict  # every duplicate and broken row in delivered_events
    foot_traffic: pd.DataFrame  # weekly visits per warehouse (T56)

    def tables(self) -> dict[str, pd.DataFrame]:
        """Every table to save, by file name (without the .parquet ending)."""
        return {
            "warehouses": self.world.warehouses,
            "docks": self.world.docks,
            "shifts": self.world.shifts,
            "employees": self.world.employees,
            "products": self.world.products,
            "stock_events": self.delivered_events,
            "foot_traffic": self.foot_traffic,
        }


def generate(cfg: GeneratorConfig | None = None, brand: Brand = NEUTRAL) -> Dataset:
    """Build everything in memory. `brand` only changes product and warehouse names (T43)."""
    cfg = cfg or GeneratorConfig()
    rng = np.random.default_rng(cfg.seed)
    fake = Faker("en_US")
    fake.seed_instance(cfg.seed)
    world = build_world(cfg, rng, fake, brand)
    events, live_events, stats, answer_key, hidden_key = simulate_events(cfg, world, rng)
    delivered, quality_key = deliver(cfg, events)
    # T56: weekly foot traffic, built last from the finished history with its own random
    # numbers, so it changes nothing above.
    foot_traffic = build_foot_traffic(cfg, world, events, answer_key, hidden_key)
    return Dataset(
        config=cfg,
        world=world,
        events=events,
        delivered_events=delivered,
        live_events=live_events,
        stats=stats,
        answer_key=answer_key,
        hidden_key=hidden_key,
        quality_key=quality_key,
        foot_traffic=foot_traffic,
    )


def write_dataset(dataset: Dataset, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, table in dataset.tables().items():
        path = out_dir / f"{name}.parquet"
        table.to_parquet(path, index=False)
        paths[name] = path
    keys = {"answer_key": dataset.answer_key, "data_quality_key": dataset.quality_key}
    for name, key in keys.items():
        if key is not None:
            path = out_dir / f"{name}.json"
            path.write_text(json.dumps(key, indent=2) + "\n", encoding="utf-8")
            paths[name] = path
    # The secret answer key goes in its own subfolder; the upload sends it to `_hidden/` in the
    # Volume, which no agent tool can read (T30).
    if dataset.hidden_key is not None:
        hidden_dir = out_dir / "hidden"
        hidden_dir.mkdir(exist_ok=True)
        paths["answer_key_hidden"] = hidden_dir / "answer_key_hidden.json"
        paths["answer_key_hidden"].write_text(
            json.dumps(dataset.hidden_key, indent=2) + "\n", encoding="utf-8"
        )
    # Live events go in a subfolder: the upload script only sends files directly in `out_dir`,
    # so they never land in the Volume as history.
    live_dir = out_dir / "live"
    live_dir.mkdir(exist_ok=True)
    paths["live_events"] = live_dir / "live_events.parquet"
    dataset.live_events.to_parquet(paths["live_events"], index=False)
    return paths
