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


def finding_chunks(findings: pd.DataFrame) -> list[dict]:
    chunks = []
    for row in findings.to_dict("records"):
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
