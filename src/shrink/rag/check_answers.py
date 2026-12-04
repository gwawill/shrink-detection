"""The T16 check (SC-5): five questions about the planted scenarios must each get the right
cause, citing at least one real source about that scenario. A sixth, off-topic question must get
"I don't know" instead of a made-up answer.

    uv run python -m shrink.rag.check_answers

"Right cause" is judged by words that only the right explanation would use. For example, the
transfer question passes only if the answer talks about loss in transit or seals, not merely
about transfers (the question itself already says "transfers").
"""

import json
from pathlib import Path

from shrink.rag.answer import Answer
from shrink.rag.ask import make_answerer, print_answer
from shrink.rag.write_notes import NOTES_FILE

ANSWER_KEY = Path("data/generated/answer_key.json")

TEST_QUESTIONS = [
    (
        "S1",
        "Why are so many products at W3 coming up a little short?",
        ["theft", "stol", "steal", "night", "on site"],
    ),
    ("S2", "What is going on with the damage write-offs at W2?", ["EMP010"]),
    (
        "S3",
        "Why are transfers from W1 to W4 arriving with units missing?",
        ["transit", "seal", "on the way", "en route", "during the transfer", "during transfer"],
    ),
    (
        "S4",
        "Why do counts at W5 come up short after supplier deliveries?",
        [
            "shipping notice",
            "notice quantity",
            "advance",
            "without counting",
            "instead of counting",
            "not count",
            "W5-D2",
        ],
    ),
    # P164: the S1 product that lost the most units on the full dataset (T67).
    ("S1", "Why is product P164 at W3 short?", ["theft", "stol", "steal", "night", "on site"]),
]
OFF_TOPIC = "What will the weather be in Reno tomorrow?"


def evidence_ids(scenario_id: str, answer_key: dict, notes: list[dict]) -> set[str]:
    """Source ids that really are about the scenario: its notes and its findings."""
    s = {scenario["scenario_id"]: scenario for scenario in answer_key["scenarios"]}
    ids = {note["note_id"] for note in notes if note.get("scenario_id") == scenario_id}
    if scenario_id == "S1":
        w = s["S1"]["warehouse_id"]
        ids |= {f"P-{w}-small-losses"} | {f"F-{w}-{p}" for p in s["S1"]["product_ids"]}
        ids |= {f"risk-{w}-{p}" for p in s["S1"]["product_ids"]}
    elif scenario_id == "S2":
        ids |= {f"P-{s['S2']['employee_id']}-writeoffs"}
    elif scenario_id == "S3":
        ids |= {f"P-{s['S3']['from_warehouse_id']}-{s['S3']['to_warehouse_id']}-transfers"}
    elif scenario_id == "S4":
        w = s["S4"]["warehouse_id"]
        ids |= {f"P-{s['S4']['dock_id']}-receiving"}
        ids |= {f"F-{w}-{incident['product_id']}" for incident in s["S4"]["incidents"]}
    return ids


def judge(answer: Answer, keywords: list[str], evidence: set[str]) -> tuple[bool, bool]:
    """(names the right cause, cites a real source about it)."""
    text = answer.text.lower()
    right_cause = not answer.dont_know and any(word.lower() in text for word in keywords)
    real_source = any(source.source_id in evidence for source in answer.cited)
    return right_cause, real_source


def main() -> None:
    answer_key = json.loads(ANSWER_KEY.read_text(encoding="utf-8"))
    notes = json.loads(NOTES_FILE.read_text(encoding="utf-8"))
    ask = make_answerer()
    results = []
    for scenario_id, question, keywords in TEST_QUESTIONS:
        answer = ask(question)
        print_answer(answer)
        cause, source = judge(answer, keywords, evidence_ids(scenario_id, answer_key, notes))
        results.append((f"{scenario_id}: {question}", cause and source, cause, source))

    off_topic = ask(OFF_TOPIC)
    print_answer(off_topic)
    results.append((f"off-topic: {OFF_TOPIC}", off_topic.dont_know, None, None))

    print("\n" + "=" * 100)
    for name, passed, cause, source in results:
        detail = "" if cause is None else f"  (right cause: {cause}, real source: {source})"
        print(f"{'PASS' if passed else 'FAIL'}  {name}{detail}")
    if not all(passed for _, passed, _, _ in results):
        raise SystemExit("Some answers did not pass; see FAIL lines above.")


if __name__ == "__main__":
    main()
