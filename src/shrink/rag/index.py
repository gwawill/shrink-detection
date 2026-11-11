"""Build the search index: split texts into chunks, embed them, store them in `rag_chunks`.

What goes in:
- every incident note and procedure (procedures are split into paragraph-sized chunks), and
- a one-sentence summary of every finding in Supabase's `findings` table.

Embeddings are made on the PC with a small free model (`fastembed`), 384 numbers per chunk, to
match the `rag_chunks.embedding` column.
"""

import pandas as pd
from fastembed import TextEmbedding
from sqlalchemy import Engine, delete, insert

from shrink.db.models import EMBEDDING_DIMENSIONS, RagChunk

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
MAX_CHUNK_WORDS = 120


class Embedder:
    """Turns text into embeddings. The model (about 130 MB) is downloaded once and cached."""

    def __init__(self, model_name: str = EMBEDDING_MODEL):
        self.model = TextEmbedding(model_name)

    def passages(self, texts: list[str]) -> list[list[float]]:
        """For the texts being stored."""
        return [vector.tolist() for vector in self.model.embed(texts)]

    def query(self, text: str) -> list[float]:
        """For a question. This model embeds questions slightly differently from passages."""
        return next(iter(self.model.query_embed([text]))).tolist()


def split_paragraphs(text: str, max_words: int = MAX_CHUNK_WORDS) -> list[str]:
    """Split on blank lines, then join small paragraphs until a chunk would pass max_words."""
    paragraphs = [p.strip() for p in text.split("\n\n") if p.strip()]
    chunks, current = [], []
    for paragraph in paragraphs:
        if current and len(" ".join([*current, paragraph]).split()) > max_words:
            chunks.append("\n\n".join(current))
            current = []
        current.append(paragraph)
    if current:
        chunks.append("\n\n".join(current))
    return chunks


def note_chunks(notes: list[dict]) -> list[dict]:
    chunks = []
    for note in notes:
        heading = note["title"]
        if note.get("warehouse_id") and note["kind"] == "incident":
            heading += f" ({note['warehouse_id']}" + (
                f", {note['date']})" if note.get("date") else ")"
            )
        pieces = split_paragraphs(note["text"]) if note["kind"] == "procedure" else [note["text"]]
        for piece in pieces:
            chunks.append(
                {
                    "source_type": "procedure" if note["kind"] == "procedure" else "incident_note",
                    "source_id": note["note_id"],
                    "warehouse_id": note.get("warehouse_id"),
                    "product_id": note.get("product_id"),
                    "chunk_date": pd.Timestamp(note["date"]).date() if note.get("date") else None,
                    "content": f"{heading}: {piece}",
                }
            )
    return chunks


def finding_summary(row: dict) -> str:
    """One readable sentence about a finding, e.g. for the language model to quote."""
    where = row["warehouse_id"] or ""
    if row.get("product_id"):
        where += f" product {row['product_id']}"
    if row.get("employee_id"):
        where += f" employee {row['employee_id']}"
    if row.get("dock_id"):
        where += f" dock {row['dock_id']}"
    if row.get("to_warehouse_id"):
        where += f" to {row['to_warehouse_id']}"
    pattern = (row.get("pattern") or "").replace("_", " ")
    size = f"{row['units']} units" if row.get("units") is not None else "an unknown amount"
    if row.get("value") is not None and row["value"] == row["value"]:  # not NaN
        size += f" worth ${row['value']:,.2f}"
    dates = ""
    if row.get("first_date") and row.get("last_date"):
        dates = f" between {row['first_date']} and {row['last_date']}"
    return (
        f"Detection finding {row['finding_id']} ({row['level']} level, pattern: {pattern}) at "
        f"{where.strip()}: {row.get('evidence') or ''}. Lost {size}{dates}."
    )


def _plain(value):
    """Turn pandas' table values back into plain Python ones. pandas marks an empty cell as NaN
    or NaT, and both count as "true" in an `if`, so without this a sentence would read
    "employee nan". Dates come back as timestamps ("2025-03-02 00:00:00"), and a whole-number
    column with gaps comes back as floats ("54.0 units")."""
    if value is None or value is pd.NaT or (isinstance(value, float) and value != value):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def finding_chunks(findings: pd.DataFrame) -> list[dict]:
    chunks = []
    for raw in findings.to_dict("records"):
        row = {column: _plain(value) for column, value in raw.items()}
        chunks.append(
            {
                "source_type": "finding",
                "source_id": row["finding_id"],
                "warehouse_id": row.get("warehouse_id"),
                "product_id": row.get("product_id"),
                "chunk_date": row.get("last_date"),
                "content": finding_summary(row),
            }
        )
    return chunks


def store_chunks(engine: Engine, chunks: list[dict], embedder: Embedder) -> int:
    """Embed every chunk and replace the whole `rag_chunks` table in one transaction."""
    vectors = embedder.passages([chunk["content"] for chunk in chunks])
    if vectors and len(vectors[0]) != EMBEDDING_DIMENSIONS:
        raise ValueError(
            f"Embeddings have {len(vectors[0])} numbers, expected {EMBEDDING_DIMENSIONS}."
        )
    rows = [{**chunk, "embedding": vector} for chunk, vector in zip(chunks, vectors, strict=True)]
    with engine.begin() as connection:
        connection.execute(delete(RagChunk))
        if rows:
            connection.execute(insert(RagChunk), rows)
    return len(rows)


def rebuild_index(engine: Engine, notes: list[dict], embedder: Embedder) -> dict[str, int]:
    """The whole index build: the notes plus the findings now in Supabase, embedded and stored.
    Returns how many chunks of each kind were stored, e.g. {"finding": 63, ...}.

    Used by `uv run python -m shrink.rag.build_index` on the PC and by the 08_build_index
    notebook in the daily Job (T23), so both build exactly the same index."""
    findings = pd.read_sql_table("findings", engine)
    chunks = note_chunks(notes) + finding_chunks(findings)
    store_chunks(engine, chunks, embedder)
    return pd.Series([c["source_type"] for c in chunks], dtype=object).value_counts().to_dict()
