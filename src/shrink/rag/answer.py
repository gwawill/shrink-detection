"""Answer a question in plain English from the data, with sources (FR-11).

1. Gather sources: the closest chunks from the search index, plus the rows of `findings` and
   `risk_scores` about any warehouse, product, employee or dock the question names.
2. Number the sources and ask the chat model to answer ONLY from them, citing numbers like [2],
   and to say it does not know when the sources do not contain the answer.
3. Return the answer together with the sources it cited.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass, field

import pandas as pd
from sqlalchemy import Engine, or_, select

from shrink.brand import load_brand
from shrink.db.models import Finding, RiskScore
from shrink.rag.index import Embedder, finding_summary
from shrink.rag.search import search

# How the prompt names the business, from the brand file (T44).
COMPANY = load_brand().description

SEARCH_K = 6
MAX_TABLE_ROWS = 4
DONT_KNOW = "I don't know based on the available data."

ANSWER_SYSTEM = (
    f"You are a loss-prevention assistant for {COMPANY}. Answer the "
    "question using ONLY the numbered sources you are given. After each claim, cite the source "
    "number in square brackets, like [2]. Explain the most likely cause of the stock loss in "
    "plain language, in at most 120 words. If the sources do not contain the answer, reply "
    f'exactly: "{DONT_KNOW}" Do not use outside knowledge and do not invent numbers.'
)

_PATTERNS = {
    "dock_id": re.compile(r"\bW\d+-D\d+\b"),
    "warehouse_id": re.compile(r"\bW\d+\b(?!-)"),
    "product_id": re.compile(r"\bP\d{3}\b"),
    "employee_id": re.compile(r"\bEMP\d{3}\b"),
}


@dataclass
class Source:
    number: int
    kind: str  # incident_note, procedure, finding, risk_score
    source_id: str
    text: str


@dataclass
class Answer:
    question: str
    text: str
    sources: list[Source]
    cited: list[Source] = field(default_factory=list)

    @property
    def dont_know(self) -> bool:
        return DONT_KNOW.lower().rstrip(".") in self.text.lower()


def named_places(question: str) -> dict[str, list[str]]:
    """Warehouse, product, employee and dock ids mentioned in the question."""
    return {name: sorted(set(p.findall(question.upper()))) for name, p in _PATTERNS.items()}


def table_sources(engine: Engine, places: dict[str, list[str]]) -> list[tuple[str, str, str]]:
    """(kind, id, text) for findings and risk scores about the named places."""
    found = []
    conditions = [
        getattr(Finding, column).in_(values) for column, values in places.items() if values
    ]
    # `.mappings()` gives each row as {column name: value}.
    with engine.connect() as connection:
        if conditions:
            rows = connection.execute(
                select(Finding.__table__)
                .where(or_(*conditions))
                .order_by(Finding.value.desc().nulls_last())
                .limit(MAX_TABLE_ROWS)
            ).mappings()
            for row in rows:
                found.append(("finding", row["finding_id"], finding_summary(dict(row))))
        if places["product_id"]:
            risks = connection.execute(
                select(RiskScore.__table__)
                .where(RiskScore.product_id.in_(places["product_id"]))
                .order_by(RiskScore.risk_rank)
                .limit(MAX_TABLE_ROWS)
            ).mappings()
            for row in risks:
                found.append(
                    (
                        "risk_score",
                        f"risk-{row['warehouse_id']}-{row['product_id']}",
                        f"Risk model (version {row['model_version']}): {row['warehouse_id']} "
                        f"{row['product_id']} has a {row['risk_score']:.0%} chance of 3+ units "
                        f"going missing in the next 30 days; it ranks #{row['risk_rank']} of all "
                        "products.",
                    )
                )
    return found


def gather_sources(engine: Engine, embedder: Embedder, question: str) -> list[Source]:
    """Search hits plus table rows, without repeats, numbered from 1."""
    items = table_sources(engine, named_places(question))
    for hit in search(engine, embedder, question, k=SEARCH_K):
        items.append((hit["source_type"], hit["source_id"], hit["content"]))
    seen, sources = set(), []
    for kind, source_id, text in items:
        if source_id in seen:
            continue
        seen.add(source_id)
        sources.append(Source(len(sources) + 1, kind, source_id, text))
    return sources


def build_prompt(question: str, sources: list[Source]) -> str:
    listed = "\n".join(f"[{s.number}] ({s.kind} {s.source_id}) {s.text}" for s in sources)
    return f"Sources:\n{listed}\n\nQuestion: {question}"


def cited_sources(text: str, sources: list[Source]) -> list[Source]:
    """The sources the answer cites, by their [n] numbers; made-up numbers are ignored."""
    by_number = {s.number: s for s in sources}
    numbers = []
    for group in re.findall(r"\[([\d,\s]+)\]", text):
        numbers += [int(n) for n in re.findall(r"\d+", group)]
    return [by_number[n] for n in dict.fromkeys(numbers) if n in by_number]


def answer_question(
    question: str,
    chat: Callable[..., str],
    retrieve: Callable[[str], list[Source]],
) -> Answer:
    sources = retrieve(question)
    text = chat(ANSWER_SYSTEM, build_prompt(question, sources), max_tokens=300, temperature=0.0)
    return Answer(question, text, sources, cited_sources(text, sources))


def as_frame(answer: Answer) -> pd.DataFrame:
    """The cited sources as a small table, for printing."""
    return pd.DataFrame(
        [(s.number, s.kind, s.source_id, s.text[:90]) for s in answer.cited],
        columns=["number", "kind", "source", "text"],
    )
