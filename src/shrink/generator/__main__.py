"""Command line: `uv run python -m shrink.generator --seed 42 --out data/generated`."""

import argparse
from pathlib import Path

from shrink.generator import GeneratorConfig, generate, write_dataset


def main(argv: list[str] | None = None) -> None:
    defaults = GeneratorConfig()
    parser = argparse.ArgumentParser(description="Generate the fake world and its stock events.")
    parser.add_argument("--seed", type=int, default=defaults.seed)
    parser.add_argument("--days", type=int, default=defaults.days)
    parser.add_argument("--out", type=Path, default=Path("data/generated"))
    args = parser.parse_args(argv)

    dataset = generate(GeneratorConfig(seed=args.seed, days=args.days))
    paths = write_dataset(dataset, args.out)
    for name, path in paths.items():
        print(f"{path}  {len(dataset.tables()[name]):>8,} rows")
    print(f"Honest miscounts planted as noise: {dataset.stats.miscounts}")


if __name__ == "__main__":
    main()
