"""Search the index by meaning: the question's embedding against every chunk's embedding.

    uv run python -m shrink.rag.search "Why do transfers to W4 arrive short?"

pgvector's cosine distance measures how different two embeddings point: 0 means the same
meaning, larger means less related. The closest chunks come first.
"""

import argparse

from dotenv import load_dotenv
from sqlalchemy import Engine, select

from shrink.db.connection import make_engine
from shrink.db.models import RagChunk
from shrink.rag.index import Embedder


def search(
    engine: Engine,
    embedder: Embedder,
    question: str,
    k: int = 5,
    warehouse_id: str | None = None,
) -> list[dict]:
    """The k chunks closest in meaning to the question, optionally only for one warehouse."""
    distance = RagChunk.embedding.cosine_distance(embedder.query(question)).label("distance")
    query = select(
        RagChunk.source_type,
        RagChunk.source_id,
        RagChunk.warehouse_id,
        RagChunk.product_id,
        RagChunk.chunk_date,
        RagChunk.content,
        distance,
    )
    if warehouse_id:
        query = query.where(RagChunk.warehouse_id == warehouse_id)
    with engine.connect() as connection:
        rows = connection.execute(query.order_by(distance).limit(k)).mappings().all()
    return [dict(row) for row in rows]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Search the incident notes and findings.")
    parser.add_argument("question")
    parser.add_argument("-k", type=int, default=5)
    parser.add_argument("--warehouse", default=None)
    args = parser.parse_args(argv)
    load_dotenv()
    for hit in search(make_engine(), Embedder(), args.question, args.k, args.warehouse):
        label = f"{hit['source_type']:<13} {hit['source_id']:<20}"
        print(f"{hit['distance']:.3f}  {label} {hit['content'][:110]}")


if __name__ == "__main__":
    main()
