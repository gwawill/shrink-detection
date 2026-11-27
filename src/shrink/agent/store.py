"""Save agent runs, their steps and their results to Supabase, as they happen.

Each write is its own small transaction. That way, a step is visible to the dashboard the moment
it is saved, while the agent is still working (FR-17), instead of only at the end.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Engine, func, insert, select, update

from shrink.agent.loop import RunResult, Step
from shrink.db.models import AgentRun, AgentStep, Investigation


@dataclass(frozen=True)
class Subject:
    """What an investigation is about.

    `id` is the alert id, the finding id, or "W3:P153" for a risk score.
    """

    type: str  # alert, risk_score or finding
    id: str
    warehouse_id: str | None = None
    product_id: str | None = None


def _now() -> datetime:
    return datetime.now(UTC)


class RunStore:
    def __init__(self, engine: Engine):
        self.engine = engine

    def start_run(self, kind: str, trigger: str, subject: Subject | None = None) -> int:
        with self.engine.begin() as connection:
            return connection.execute(
                insert(AgentRun)
                .values(
                    kind=kind,
                    trigger=trigger,
                    subject_type=subject.type if subject else None,
                    subject_id=subject.id if subject else None,
                    status="running",
                    started_at=_now(),
                )
                .returning(AgentRun.run_id)
            ).scalar_one()

    def add_step(self, run_id: int, step: Step) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                insert(AgentStep).values(
                    run_id=run_id,
                    agent=step.agent,
                    round=step.round,
                    kind=step.kind,
                    tool_name=step.tool_name,
                    arguments=step.arguments,
                    reason=step.reason,
                    result_summary=step.result_summary,
                    result_rows=step.result_rows,
                )
            )

    def finish_run(self, run_id: int, result: RunResult) -> None:
        self._close(
            run_id,
            status=result.status,
            stop_reason=result.stop_reason,
            rounds=result.rounds,
            model_calls=result.model_calls,
            tool_calls=result.tool_calls,
            error=result.error,
        )

    def fail_run(self, run_id: int, error: str) -> None:
        """For errors outside the loop, such as Supabase going away halfway."""
        self._close(run_id, status="failed", stop_reason="error outside the loop", error=error)

    def _close(self, run_id: int, **values: Any) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                update(AgentRun)
                .where(AgentRun.run_id == run_id)
                .values(**values, finished_at=_now())
            )

    def save_investigation(self, run_id: int, subject: Subject, case: dict[str, Any]) -> None:
        with self.engine.begin() as connection:
            connection.execute(
                insert(Investigation).values(
                    run_id=run_id,
                    warehouse_id=subject.warehouse_id,
                    product_id=subject.product_id,
                    likely_cause=case["likely_cause"],
                    pattern=case["pattern"],
                    confidence=case["confidence"],
                    confidence_reason=case.get("confidence_reason"),
                    evidence=case.get("evidence"),
                    next_action=case.get("next_action"),
                    objections_answered=case.get("objections_answered"),
                )
            )

    def open_run(self, subject: Subject, stale_minutes: int = 15) -> int | None:
        """A run for this subject that is still going, or None.

        A run "running" for longer than `stale_minutes` is ignored: no investigation takes that
        long (the single investigator's limit is 2 minutes, the team's 10), so it must have died
        without being closed, for example when the API was restarted mid-run."""
        since = _now() - timedelta(minutes=stale_minutes)
        with self.engine.connect() as connection:
            return connection.scalar(
                select(AgentRun.run_id)
                .where(AgentRun.subject_type == subject.type)
                .where(AgentRun.subject_id == subject.id)
                .where(AgentRun.status == "running")
                .where(AgentRun.started_at >= since)
                .order_by(AgentRun.run_id.desc())
                .limit(1)
            )

    def open_discovery(self, stale_minutes: int = 30) -> int | None:
        """A discovery run that is still going, or None. Its limit is 20 minutes, so one
        "running" for longer than `stale_minutes` died without being closed and is ignored."""
        since = _now() - timedelta(minutes=stale_minutes)
        with self.engine.connect() as connection:
            return connection.scalar(
                select(AgentRun.run_id)
                .where(AgentRun.kind == "discovery")
                .where(AgentRun.status == "running")
                .where(AgentRun.started_at >= since)
                .order_by(AgentRun.run_id.desc())
                .limit(1)
            )

    def count_started(self, kind: str, trigger: str, hours: int = 24) -> int:
        """How many runs of this kind and trigger started in the last `hours`. Counted in the
        database, so the cap still holds after the API restarts."""
        since = _now() - timedelta(hours=hours)
        with self.engine.connect() as connection:
            return connection.scalar(
                select(func.count())
                .select_from(AgentRun)
                .where(AgentRun.kind == kind)
                .where(AgentRun.trigger == trigger)
                .where(AgentRun.started_at >= since)
            )

    def latest_case_run(self, subject: Subject, days: int = 7) -> int | None:
        """The newest run from the last `days` that wrote a case file for this subject."""
        since = _now() - timedelta(days=days)
        with self.engine.connect() as connection:
            return connection.scalar(
                select(AgentRun.run_id)
                .join(Investigation, Investigation.run_id == AgentRun.run_id)
                .where(AgentRun.subject_type == subject.type)
                .where(AgentRun.subject_id == subject.id)
                .where(AgentRun.started_at >= since)
                .order_by(AgentRun.run_id.desc())
                .limit(1)
            )

    def recently_finished(self, subject: Subject, days: int = 7) -> bool:
        """True if this subject already has a finished investigation from the last `days`."""
        since = _now() - timedelta(days=days)
        with self.engine.connect() as connection:
            found = connection.execute(
                select(AgentRun.run_id)
                .where(AgentRun.subject_type == subject.type)
                .where(AgentRun.subject_id == subject.id)
                .where(AgentRun.kind.in_(["investigation", "team_investigation"]))
                .where(AgentRun.status == "finished")
                .where(AgentRun.started_at >= since)
                .limit(1)
            ).first()
        return found is not None
