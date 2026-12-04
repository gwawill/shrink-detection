"""The T15 check: for each planted scenario, does a search find a related note in its top 3?

    uv run python -m shrink.rag.check_search

The questions are what a manager might ask. They name the place, but not the cause, so the
search has to find the notes that explain it.
"""

import json

from dotenv import load_dotenv

from shrink.db.connection import make_engine
from shrink.rag.index import Embedder
from shrink.rag.search import search
from shrink.rag.write_notes import NOTES_FILE

TOP_K = 3

SCENARIO_QUESTIONS = {
    "S1": "Why are so many products at W3 coming up a little short?",
    "S2": "Why does W2 have so many damaged stock write-offs?",
    "S3": "Why do stock transfers from W1 arrive at W4 with units missing?",
    "S4": "Why do counts at W5 come up short after supplier deliveries?",
}


def related_hits(hits: list[dict], notes: list[dict], scenario_id: str) -> list[str]:
    """Source ids among `hits` that are notes written about `scenario_id`."""
    about = {note["note_id"] for note in notes if note.get("scenario_id") == scenario_id}
    return [hit["source_id"] for hit in hits if hit["source_id"] in about]


def main() -> None:
    load_dotenv()
    notes = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
    engine, embedder = make_engine(), Embedder()
    passed = True
    for scenario_id, question in SCENARIO_QUESTIONS.items():
        hits = search(engine, embedder, question, k=TOP_K)
        related = related_hits(hits, notes, scenario_id)
        passed &= bool(related)
        print(f"{'PASS' if related else 'FAIL'}  {scenario_id}: {question}")
        for rank, hit in enumerate(hits, start=1):
            mark = "<- about this scenario" if hit["source_id"] in related else ""
            print(f"      {rank}. {hit['distance']:.3f} {hit['source_id']:<18} {mark}")
    if not passed:
        raise SystemExit("At least one scenario had no related note in its top 3.")


if __name__ == "__main__":
    main()
