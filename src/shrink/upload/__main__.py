"""Command line: `uv run python -m shrink.upload`.

Reads the Databricks login from `.env` (DATABRICKS_HOST and DATABRICKS_TOKEN).
"""

import argparse
from pathlib import Path

from databricks.sdk import WorkspaceClient
from dotenv import load_dotenv

from shrink.brand import BRAND_FILE, VOLUME_BRAND_PATH
from shrink.upload.sync import DEFAULT_VOLUME, sync_folder


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        description="Upload new or changed generated files into the Databricks Volume."
    )
    parser.add_argument("--source", type=Path, default=Path("data/generated"))
    parser.add_argument("--volume", default=DEFAULT_VOLUME)
    parser.add_argument(
        "--dry-run", action="store_true", help="Show what would be uploaded, upload nothing."
    )
    args = parser.parse_args(argv)

    load_dotenv()
    client = WorkspaceClient()
    # T44: the gitignored brand file goes up too, so notebooks on Databricks use the brand.
    extra = {VOLUME_BRAND_PATH: BRAND_FILE}
    plan = sync_folder(client, args.source, args.volume, dry_run=args.dry_run, extra=extra)

    verb = "Would upload" if args.dry_run else "Uploaded"
    for path in plan.upload:
        print(f"{verb:<13} {args.volume}/{path}")
    for path in plan.unchanged:
        print(f"{'Unchanged':<13} {args.volume}/{path}")
    print(f"{verb} {len(plan.upload)} file(s), {len(plan.unchanged)} unchanged.")


if __name__ == "__main__":
    main()
