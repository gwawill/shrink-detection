"""Tests for incident notes, chunking, finding summaries and embeddings (T15: FR-3, FR-11)."""

from collections import Counter
from datetime import date

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import BigInteger
from sqlalchemy.ext.compiler import compiles

from shrink.generator import GeneratorConfig, generate
from shrink.rag.check_search import related_hits
from shrink.rag.index import Embedder, finding_summary, note_chunks, split_paragraphs
from shrink.rag.notes import NOISE_NOTES, NOTES_PER_SCENARIO, PROCEDURES, make_briefs, write_notes


@pytest.fixture(scope="module")
def dataset():
    return generate(GeneratorConfig(seed=11, days=90, n_products=20))


@pytest.fixture(scope="module")
def briefs(dataset):
    return make_briefs(dataset.answer_key, dataset.world.products, dataset.world.warehouses, 42)


def test_briefs_cover_every_scenario_plus_noise_and_procedures(dataset, briefs):
    kinds = Counter(brief.scenario_id for brief in briefs if brief.kind == "incident")
    s6 = next(s for s in dataset.answer_key["scenarios"] if s["scenario_id"] == "S6")
    assert kinds == {
        "S1": NOTES_PER_SCENARIO,
        "S2": NOTES_PER_SCENARIO,
        "S3": NOTES_PER_SCENARIO,
        "S4": NOTES_PER_SCENARIO,
        None: NOISE_NOTES,
        **({"S6": len(s6["break_ins"])} if s6["break_ins"] else {}),  # one per break-in (T66)
    }
    assert sum(brief.kind == "procedure" for brief in briefs) == len(PROCEDURES)
    assert len({brief.note_id for brief in briefs}) == len(briefs)


def test_briefs_are_repeatable(dataset, briefs):
    again = make_briefs(dataset.answer_key, dataset.world.products, dataset.world.warehouses, 42)
    assert again == briefs


def test_scenario_briefs_carry_the_right_facts(dataset, briefs):
    s = {scenario["scenario_id"]: scenario for scenario in dataset.answer_key["scenarios"]}
    for brief in briefs:
        if brief.scenario_id == "S1":
            assert (
                s["S1"]["warehouse_id"] in brief.facts
                and brief.product_id in s["S1"]["product_ids"]
            )
        elif brief.scenario_id == "S2":
            assert s["S2"]["employee_id"] in brief.facts
        elif brief.scenario_id == "S3":
            assert (
                s["S3"]["from_warehouse_id"] in brief.facts
                and s["S3"]["to_warehouse_id"] in brief.facts
            )
        elif brief.scenario_id == "S4":
            assert s["S4"]["dock_id"] in brief.facts


def test_the_answer_key_never_leaks_into_searchable_text(briefs):
    notes = write_notes(briefs, lambda system, user: user)  # fake model: echo the facts
    for chunk in note_chunks(notes):
        assert "scenario" not in chunk["content"].lower()
        assert not any(f"S{i}" in chunk["content"].split() for i in range(1, 5))


def test_write_notes_uses_the_model_for_every_brief(briefs):
    calls = []

    def fake_chat(system, user):
        calls.append(system)
        return "written text"

    notes = write_notes(briefs, fake_chat)
    assert len(notes) == len(calls) == len(briefs)
    assert all(note["text"] == "written text" for note in notes)


def test_procedures_are_split_and_incidents_are_kept_whole():
    long_procedure = "\n\n".join(["word " * 70] * 3)
    notes = [
        {"note_id": "N1", "kind": "procedure", "title": "Counts", "text": long_procedure},
        {
            "note_id": "N2",
            "kind": "incident",
            "title": "Note",
            "text": "short text",
            "warehouse_id": "W3",
            "date": "2025-03-01",
        },
    ]
    chunks = note_chunks(notes)
    assert [c["source_id"] for c in chunks].count("N1") == 3
    incident = next(c for c in chunks if c["source_id"] == "N2")
    assert incident["content"] == "Note (W3, 2025-03-01): short text"
    assert incident["source_type"] == "incident_note"


def test_split_paragraphs_joins_small_ones():
    assert split_paragraphs("a b\n\nc d\n\ne f", max_words=4) == ["a b\n\nc d", "e f"]


def test_finding_summary_reads_well():
    text = finding_summary(
        {
            "finding_id": "P-W5-D2-receiving",
            "level": "dock",
            "pattern": "one_dock",
            "warehouse_id": "W5",
            "dock_id": "W5-D2",
            "evidence": "counts after a delivery at W5-D2 came up short 31% of the time",
            "units": 479,
            "value": 31000.5,
            "first_date": "2025-01-20",
            "last_date": "2025-05-24",
        }
    )
    assert "pattern: one dock" in text
    assert "W5 dock W5-D2" in text
    assert "479 units worth $31,000.50" in text


def test_related_hits():
    notes = [{"note_id": "N1", "scenario_id": "S1"}, {"note_id": "N2", "scenario_id": None}]
    hits = [{"source_id": "N2"}, {"source_id": "F-W3-P009"}, {"source_id": "N1"}]
    assert related_hits(hits, notes, "S1") == ["N1"]


def test_embeddings_put_related_text_closer():
    embedder = Embedder()
    theft, drill = embedder.passages(
        [
            "Expensive running shoes were missing from the locked cage after the night shift.",
            "A fire drill was held at the start of the day shift; the building was cleared.",
        ]
    )
    question = embedder.query("Why is high-value stock disappearing overnight?")
    assert len(question) == 384

    def cosine(a, b):
        return float(np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b)))

    assert cosine(question, theft) > cosine(question, drill)


# ---- the shared index build (T23) --------------------------------------------------------------


@compiles(BigInteger, "sqlite")
def _bigint_as_integer(type_, compiler, **kw):
    """SQLite only numbers rows by itself for INTEGER primary keys, not BIGINT ones."""
    return "INTEGER"


class ZeroEmbedder:
    """Stands in for the real model: 384 zeros per text, no download."""

    def passages(self, texts):
        return [[0.0] * 384 for _ in texts]


def test_rebuild_index_replaces_rag_chunks_with_notes_and_findings():
    from sqlalchemy import create_engine, func, insert, select

    from shrink.db.models import Base, Finding, RagChunk
    from shrink.rag.index import rebuild_index

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[Finding.__table__, RagChunk.__table__])
    finding = {
        "finding_id": "F-W3-P009",
        "level": "product",
        "pattern": "many_small_losses",
        "warehouse_id": "W3",
        "product_id": "P009",
        "first_date": date(2025, 3, 2),  # every real finding has both dates
        "last_date": date(2025, 5, 3),
        "units": 54,
        "value": 13000.0,
        "evidence": "6 short counts",
    }
    with engine.begin() as connection:
        connection.execute(insert(Finding), [finding])
    notes = [
        {
            "note_id": "N001",
            "kind": "incident",
            "title": "Missing stock",
            "text": "Short again.",
            "warehouse_id": "W3",
            "product_id": "P009",
            "date": "2025-03-21",
        },
        {"note_id": "N023", "kind": "procedure", "title": "Cycle counts", "text": "Count blind."},
    ]

    first = rebuild_index(engine, notes, ZeroEmbedder())
    second = rebuild_index(engine, notes, ZeroEmbedder())  # a rerun replaces, never adds

    assert first == second == {"incident_note": 1, "procedure": 1, "finding": 1}
    with engine.connect() as connection:
        ids = set(connection.execute(select(RagChunk.source_id)).scalars())
        texts = list(connection.execute(select(RagChunk.content)).scalars())
        rows = connection.execute(select(func.count()).select_from(RagChunk)).scalar()
    assert ids == {"N001", "N023", "F-W3-P009"}
    assert rows == 3
    assert not any("nan" in text for text in texts)


def test_finding_sentences_have_no_nan_and_plain_dates():
    """What pandas really returns when it reads the findings table: NaN for empty text,
    timestamps for dates, and floats for a whole-number column that has gaps."""
    from shrink.rag.index import finding_chunks

    findings = pd.DataFrame(
        [
            {
                "finding_id": "P-W3-small-losses",
                "level": "warehouse",
                "pattern": "many_small_losses",
                "warehouse_id": "W3",
                "product_id": np.nan,
                "employee_id": np.nan,
                "dock_id": np.nan,
                "to_warehouse_id": np.nan,
                "first_date": pd.Timestamp("2025-03-02"),
                "last_date": pd.Timestamp("2025-06-11"),
                "units": 433.0,
                "value": 97000.0,
                "evidence": "10 of the warehouse's most expensive products are short",
            },
            {
                "finding_id": "P-W1-W4-transfers",
                "level": "route",
                "pattern": "transfer_mismatch",
                "warehouse_id": "W1",
                "product_id": np.nan,
                "employee_id": np.nan,
                "dock_id": np.nan,
                "to_warehouse_id": "W4",
                "first_date": pd.NaT,
                "last_date": pd.NaT,
                "units": np.nan,
                "value": np.nan,
                "evidence": "12 of 40 transfers arrived short",
            },
        ]
    )
    first, second = finding_chunks(findings)
    assert "nan" not in first["content"] and "nan" not in second["content"]
    assert "at W3: 10 of" in first["content"]
    assert "Lost 433 units worth $97,000.00 between 2025-03-02 and 2025-06-11." in first["content"]
    assert first["chunk_date"] == date(2025, 6, 11)
    assert "at W1 to W4: 12 of 40" in second["content"]
    assert "Lost an unknown amount." in second["content"]
    assert second["product_id"] is None and second["chunk_date"] is None
