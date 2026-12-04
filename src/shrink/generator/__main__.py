"""Command line: `uv run python -m shrink.generator --seed 42 --out data/generated`."""

import argparse
from pathlib import Path

from shrink.brand import load_brand
from shrink.generator import GeneratorConfig, generate, write_dataset

OUT_EVENTS = ("shipped", "sold")  # what leaves the warehouses: bulk shipments and store sales


def planted_loss_share(dataset) -> dict:
    """SC-32: the planted loss as a share of the value shipped out (T69).

    "Shipped out" is everything that leaves the warehouses in the history, priced at each
    product's unit price. Real distribution centres lose a fraction of a percent; before T67 and
    T68 the planted scenarios came to about 0.4%. The secret S5 is counted separately, so the
    public figure never depends on it.
    """
    price = dataset.world.products.set_index("product_id")["unit_price"]
    out = dataset.events[dataset.events["event_type"].isin(OUT_EVENTS)]
    shipped_out = float((out["quantity"] * out["product_id"].map(price)).sum())
    public = sum(s["value_lost"] for s in (dataset.answer_key or {}).get("scenarios", []))
    hidden = sum(s["value_lost"] for s in (dataset.hidden_key or {}).get("scenarios", []))
    return {
        "shipped_out": round(shipped_out, 2),
        "public": round(public, 2),
        "hidden": round(hidden, 2),
        "public_share": public / shipped_out if shipped_out else 0.0,
        "total_share": (public + hidden) / shipped_out if shipped_out else 0.0,
    }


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
        print("S6 is a simulated assumption: more area crime means more break-ins (T66)")
    if dataset.hidden_key:
        # Only that it exists: its details stay in the file, away from the screen.
        print("S5 hidden scenario planted (details in hidden/answer_key_hidden.json)")
    if dataset.answer_key:
        share = planted_loss_share(dataset)
        line = (
            f"Planted loss: ${share['public']:,.2f} of ${share['shipped_out']:,.2f} shipped out "
            f"({share['public_share']:.2%})"
        )
        if dataset.hidden_key:
            line += f"; {share['total_share']:.2%} with S5"
        print(line)


if __name__ == "__main__":
    main()
