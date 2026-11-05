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

from shrink.generator.config import GeneratorConfig
from shrink.generator.events import SimulationStats, simulate_events
from shrink.generator.world import World, build_world

__all__ = ["Dataset", "GeneratorConfig", "generate", "write_dataset"]


@dataclass(frozen=True)
class Dataset:
    config: GeneratorConfig
    world: World
    events: pd.DataFrame
    stats: SimulationStats
    answer_key: dict | None  # None when no shrink was planted

    def tables(self) -> dict[str, pd.DataFrame]:
        """Every table to save, by file name (without the .parquet ending)."""
        return {
            "warehouses": self.world.warehouses,
            "docks": self.world.docks,
            "shifts": self.world.shifts,
            "employees": self.world.employees,
            "products": self.world.products,
            "stock_events": self.events,
        }


def generate(cfg: GeneratorConfig | None = None) -> Dataset:
    cfg = cfg or GeneratorConfig()
    rng = np.random.default_rng(cfg.seed)
    fake = Faker("en_US")
    fake.seed_instance(cfg.seed)
    world = build_world(cfg, rng, fake)
    events, stats, answer_key = simulate_events(cfg, world, rng)
    return Dataset(config=cfg, world=world, events=events, stats=stats, answer_key=answer_key)


def write_dataset(dataset: Dataset, out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = {}
    for name, table in dataset.tables().items():
        path = out_dir / f"{name}.parquet"
        table.to_parquet(path, index=False)
        paths[name] = path
    if dataset.answer_key is not None:
        path = out_dir / "answer_key.json"
        path.write_text(json.dumps(dataset.answer_key, indent=2) + "\n", encoding="utf-8")
        paths["answer_key"] = path
    return paths
