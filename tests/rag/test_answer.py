"""Tests for the answer step and its judging, with a fake model and fake sources (T16)."""

from shrink.rag.answer import (
    DONT_KNOW,
    Answer,
    Source,
    answer_question,
    build_prompt,
    cited_sources,
    named_places,
)
from shrink.rag.check_answers import evidence_ids, judge

SOURCES = [
    Source(1, "finding", "P-W3-small-losses", "10 expensive products short at W3."),
    Source(2, "incident_note", "N001", "Night shift had one person near the cage."),
    Source(3, "incident_note", "N013", "Forklift battery failed."),
]


def test_named_places():
    places = named_places("Why is P009 short at W3, and what about dock W5-D2 and emp010?")
    assert places == {
        "dock_id": ["W5-D2"],
        "warehouse_id": ["W3"],
        "product_id": ["P009"],
        "employee_id": ["EMP010"],
    }


def test_prompt_numbers_every_source():
    prompt = build_prompt("Why?", SOURCES)
    assert "[1] (finding P-W3-small-losses)" in prompt
    assert "[3] (incident_note N013)" in prompt
    assert prompt.endswith("Question: Why?")


def test_citations_are_read_and_made_up_numbers_ignored():
    text = "Theft on the night shift [2]. Mostly expensive items [1, 2]. Also [9]."
    assert [s.source_id for s in cited_sources(text, SOURCES)] == ["N001", "P-W3-small-losses"]


def test_answer_question_passes_sources_to_the_model():
    seen = {}

    def fake_chat(system, user, **settings):
        seen.update(system=system, user=user, settings=settings)
        return "Likely theft from the cage at night [2]."

    answer = answer_question("Why is W3 short?", fake_chat, lambda q: SOURCES)
    assert "ONLY the numbered sources" in seen["system"]
    assert "[2] (incident_note N001)" in seen["user"]
    assert seen["settings"]["temperature"] == 0.0
    assert [s.source_id for s in answer.cited] == ["N001"]
    assert not answer.dont_know


def test_dont_know_is_recognised():
    assert Answer("q", DONT_KNOW, []).dont_know
    assert Answer("q", "i don't know based on the available data", []).dont_know


def test_judge_needs_the_right_cause_and_a_real_source():
    evidence = {"P-W3-small-losses", "N001"}
    good = Answer("q", "Night theft [2].", SOURCES, [SOURCES[1]])
    wrong_cause = Answer("q", "Forklift trouble [3].", SOURCES, [SOURCES[2]])
    no_source = Answer("q", "Night theft.", SOURCES, [])
    keywords = ["theft", "night"]
    assert judge(good, keywords, evidence) == (True, True)
    assert judge(wrong_cause, keywords, evidence) == (False, False)
    assert judge(no_source, keywords, evidence) == (True, False)


def test_evidence_ids_follow_the_answer_key():
    answer_key = {
        "scenarios": [
            {"scenario_id": "S1", "warehouse_id": "W3", "product_ids": ["P009"]},
            {"scenario_id": "S2", "employee_id": "EMP010"},
            {"scenario_id": "S3", "from_warehouse_id": "W1", "to_warehouse_id": "W4"},
            {
                "scenario_id": "S4",
                "warehouse_id": "W5",
                "dock_id": "W5-D2",
                "incidents": [{"product_id": "P051"}],
            },
        ]
    }
    notes = [{"note_id": "N007", "scenario_id": "S3"}, {"note_id": "N013", "scenario_id": None}]
    assert evidence_ids("S1", answer_key, notes) == {
        "P-W3-small-losses",
        "F-W3-P009",
        "risk-W3-P009",
    }
    assert evidence_ids("S3", answer_key, notes) == {"N007", "P-W1-W4-transfers"}
    assert evidence_ids("S4", answer_key, notes) == {"P-W5-D2-receiving", "F-W5-P051"}
