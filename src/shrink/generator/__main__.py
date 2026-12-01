"""Command line: `uv run python -m shrink.generator --seed 42 --out data/generated`."""

import argparse
from pathlib import Path

from shrink.brand import load_brand
from shrink.generator import GeneratorConfig, generate, write_dataset


def main(argv: list[str] | None = None) -> None:
    defaults = GeneratorConfig()
    parser = argparse.ArgumentParser(description="Generate the fake world and its stock events.")
    parser.add_argument("--seed", type=int, default=defaults.seed)
    parser.add_argument("--days", type=int, default=defaults.days)
    parser.add_argument("--out", type=Path, default=Path("data/generated"))
    parser.add_argument(
        "--honest", action="store_true", help="Do not plant any shrink (no answer key)."
    )
    parser.add_argument(
        "--with-hidden",
        action="store_true",
        help="Also plant the secret fifth scenario for the discovery agent (T30).",
    )
    args = parser.parse_args(argv)

    # T43: product and warehouse names come from brand.local.json if it exists.
    brand = load_brand()
    print(f"Brand: {brand.name}")
    dataset = generate(
        GeneratorConfig(
            seed=args.seed,
            days=args.days,
            plant_shrink=not args.honest,
            plant_hidden=args.with_hidden,
        ),
        brand,
    )
    paths = write_dataset(dataset, args.out)
    tables = {**dataset.tables(), "live_events": dataset.live_events}
    for name, path in paths.items():
        rows = f"{len(tables[name]):>8,} rows" if name in tables else ""
        print(f"{path}  {rows}")
    print(f"Honest miscounts planted as noise: {dataset.stats.miscounts}")
    quality = dataset.quality_key
    print(
        f"Delivery problems for Silver: {quality['duplicate_rows']} duplicate rows, "
        f"{len(quality['broken_rows'])} broken rows "
        f"({quality['clean_events']:,} real events in {quality['delivered_rows']:,} rows)"
    )
    for s in (dataset.answer_key or {}).get("scenarios", []):
        print(
            f"{s['scenario_id']} {s['type']:<24} {len(s['incidents']):>4} incidents  "
            f"{s['units_lost']:>5} units  ${s['value_lost']:>10,.2f}"
        )
    if any(s["scenario_id"] == "S6" for s in (dataset.answer_key or {}).get("scenarios", [])):
        print("S6 is a simulated assumption: more area crime means more outside theft (T64)")
    if dataset.hidden_key:
        # Only that it exists: its details stay in the file, away from the screen.
        print("S5 hidden scenario planted (details in hidden/answer_key_hidden.json)")


if __name__ == "__main__":
    main()
