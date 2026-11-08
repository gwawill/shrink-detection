"""Command line: let the chat model write the incident notes, once.

    uv run python -m shrink.rag.write_notes            # skips if the notes already exist
    uv run python -m shrink.rag.write_notes --force    # write them again

Reads the generated world and answer key from data/generated/ and saves
data/generated/notes/notes.json.
"""

import argparse
import json
import time
from pathlib import Path

import pandas as pd

from shrink.rag.llm import CHAT_MODEL, DatabricksChat
from shrink.rag.notes import make_briefs, write_notes

DATA = Path("data/generated")
NOTES_FILE = DATA / "notes" / "notes.json"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Write the incident notes with the chat model.")
    parser.add_argument("--force", action="store_true", help="rewrite existing notes")
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    if NOTES_FILE.is_file() and not args.force:
        print(f"{NOTES_FILE} already exists; use --force to write the notes again.")
        return
    answer_key = json.loads((DATA / "answer_key.json").read_text(encoding="utf-8"))
    briefs = make_briefs(
        answer_key,
        pd.read_parquet(DATA / "products.parquet"),
        pd.read_parquet(DATA / "warehouses.parquet"),
        args.seed,
    )
    print(f"Writing {len(briefs)} notes with {CHAT_MODEL}...")
    started = time.monotonic()
    notes = write_notes(briefs, DatabricksChat())
    NOTES_FILE.parent.mkdir(parents=True, exist_ok=True)
    NOTES_FILE.write_text(json.dumps(notes, indent=2) + "\n", encoding="utf-8")
    print(f"Saved {len(notes)} notes to {NOTES_FILE} in {time.monotonic() - started:.0f}s.")


if __name__ == "__main__":
    main()
