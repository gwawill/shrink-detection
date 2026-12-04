"""Command line: ask a question about the shrink data.

uv run python -m shrink.rag.ask "Why are so many products at W3 coming up a little short?"
"""

import argparse
import textwrap

from dotenv import load_dotenv

from shrink.db.connection import make_engine
from shrink.rag.answer import answer_question, gather_sources
from shrink.rag.index import Embedder
from shrink.rag.llm import DatabricksChat


def make_answerer():
    """Everything needed to answer questions, set up once."""
    load_dotenv()
    engine, embedder, chat = make_engine(), Embedder(), DatabricksChat()
    return lambda question: answer_question(
        question, chat, lambda q: gather_sources(engine, embedder, q)
    )


def print_answer(answer) -> None:
    print(f"\nQ: {answer.question}\n")
    print(textwrap.fill(answer.text, 100))
    print("\nCited sources:" if answer.cited else "\n(no sources cited)")
    for source in answer.cited:
        print(f"  [{source.number}] {source.kind:<13} {source.source_id:<20} {source.text[:70]}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Ask a question about the shrink data.")
    parser.add_argument("question")
    args = parser.parse_args(argv)
    print_answer(make_answerer()(args.question))


if __name__ == "__main__":
    main()
