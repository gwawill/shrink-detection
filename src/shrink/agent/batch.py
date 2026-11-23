"""The daily batch trigger: investigate up to 10 subjects after each publish (FR-15).

    uv run python -m shrink.agent.batch --dry-run   # only list what would be investigated
    uv run python -m shrink.agent.batch             # investigate them

The subjects, in order: the top 5 risk scores, then every finding that is not about a single
product (warehouse, employee, route and dock findings). A subject that already has a finished
investigation from the last 7 days is skipped, so running twice in a day starts nothing new.
"""

import argparse
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import Engine, select

from shrink.agent.client import ChatModel, DatabricksToolChat
from shrink.agent.investigate import default_embedder, investigate
from shrink.agent.loop import RunResult
from shrink.agent.store import RunStore, Subject
from shrink.db.models import Finding, RiskScore

MAX_SUBJECTS = 10
TOP_RISKS = 5
SKIP_DAYS = 7


@dataclass
class BatchItem:
    subject: Subject
    run_id: int | None = None
    result: RunResult | None = None
    seconds: float = 0.0

    @property
    def status(self) -> str:
        if self.run_id is None:
            return "not run"
        return self.result.status if self.result else "failed"


def candidates(engine: Engine) -> list[Subject]:
    """Every subject the batch would like to investigate, in priority order."""
    with engine.connect() as connection:
        risks = connection.execute(
            select(RiskScore.warehouse_id, RiskScore.product_id)
            .order_by(RiskScore.risk_rank)
            .limit(TOP_RISKS)
        ).all()
        findings = connection.execute(
            select(Finding.finding_id, Finding.warehouse_id, Finding.product_id)
            .where(Finding.level != "product")
            .order_by(Finding.value.desc().nulls_last())
        ).all()
    return [Subject("risk_score", f"{w}:{p}", w, p) for w, p in risks] + [
        Subject("finding", finding_id, w, p) for finding_id, w, p in findings
    ]


def select_subjects(engine: Engine, limit: int = MAX_SUBJECTS) -> list[Subject]:
    store = RunStore(engine)
    fresh = [s for s in candidates(engine) if not store.recently_finished(s, SKIP_DAYS)]
    return fresh[:limit]


def run_batch(
    engine: Engine,
    chat: ChatModel,
    limit: int = MAX_SUBJECTS,
    embedder_factory: Callable[[], Any] | None = None,
    log: Callable[[str], None] = print,
    sql_runner: Any | None = None,
    mode: str = "single",
) -> list[BatchItem]:
    """Investigate the selected subjects one after another. One failure does not stop the rest.

    `mode` is "single" (the investigator, Part A) or "team" (the six-agent team, Part C, FR-19).

    The embedder is created at most once, and shared by every investigation in the batch.
    """
    shared: dict[str, Any] = {}

    def embedder():
        if "embedder" not in shared:
            shared["embedder"] = embedder_factory()
        return shared["embedder"]

    if mode not in ("single", "team"):
        raise ValueError(f"mode must be single or team, not {mode!r}")
    from shrink.agent.team import investigate_team  # here: team.py imports this module's peers

    run_one = investigate_team if mode == "team" else investigate
    items = [BatchItem(subject) for subject in select_subjects(engine, limit)]
    log(f"{len(items)} subject(s) to investigate, mode {mode}")
    for number, item in enumerate(items, start=1):
        started = time.monotonic()
        item.run_id, item.result = run_one(
            engine,
            item.subject.type,
            item.subject.id,
            chat,
            trigger="batch",
            embedder_factory=embedder if embedder_factory else None,
            sql_runner=sql_runner,
        )
        item.seconds = time.monotonic() - started
        pattern = (item.result.result or {}).get("pattern", "-") if item.result else "-"
        log(
            f"{number:2}. {item.subject.type} {item.subject.id}: {item.status}, "
            f"pattern {pattern}, run {item.run_id}, {item.seconds:.0f} s"
        )
    return items


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Investigate the day's top subjects.")
    parser.add_argument("--limit", type=int, default=MAX_SUBJECTS)
    parser.add_argument("--dry-run", action="store_true", help="only list the subjects")
    parser.add_argument("--mode", choices=["single", "team"], default="single")
    args = parser.parse_args(argv)
    load_dotenv()
    from shrink.db.connection import make_engine

    engine = make_engine()
    if args.dry_run:
        for subject in select_subjects(engine, args.limit):
            print(f"{subject.type:10} {subject.id}")
        return
    from shrink.agent.sql import SqlRunner

    run_batch(
        engine,
        DatabricksToolChat(),
        args.limit,
        default_embedder,
        sql_runner=SqlRunner(),
        mode=args.mode,
    )


if __name__ == "__main__":
    main()
