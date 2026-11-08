"""Command line: build the search index in Supabase.

    uv run python -m shrink.rag.build_index

Reads the saved incident notes and the published findings, embeds them, and replaces the
`rag_chunks` table. Run it again after re-publishing findings or rewriting notes.
"""

import json
import time

import pandas as pd
from dotenv import load_dotenv

from shrink.db.connection import make_engine
from shrink.rag.index import Embedder, finding_chunks, note_chunks, store_chunks
from shrink.rag.write_notes import NOTES_FILE


def main() -> None:
    load_dotenv()
    if not NOTES_FILE.is_file():
        raise SystemExit(f"No notes at {NOTES_FILE}. Run: uv run python -m shrink.rag.write_notes")
    started = time.monotonic()
    notes = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
    engine = make_engine()
    findings = pd.read_sql_table("findings", engine)
    chunks = note_chunks(notes) + finding_chunks(findings)
    stored = store_chunks(engine, chunks, Embedder())
    kinds = pd.Series([chunk["source_type"] for chunk in chunks]).value_counts().to_dict()
    print(f"Stored {stored} chunks in rag_chunks {kinds} in {time.monotonic() - started:.0f}s.")


if __name__ == "__main__":
    main()
