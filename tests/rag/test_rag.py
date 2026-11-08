"""Tests for incident notes, chunking, finding summaries and embeddings (T15: FR-3, FR-11)."""

from collections import Counter

import numpy as np
import pytest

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


def test_briefs_cover_every_scenario_plus_noise_and_procedures(briefs):
    kinds = Counter(brief.scenario_id for brief in briefs if brief.kind == "incident")
    assert kinds == {
        "S1": NOTES_PER_SCENARIO,
        "S2": NOTES_PER_SCENARIO,
        "S3": NOTES_PER_SCENARIO,
        "S4": NOTES_PER_SCENARIO,
        None: NOISE_NOTES,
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
