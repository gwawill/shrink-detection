"""Start an investigation (T34: FR-25, NFR-15) or a discovery run (T39: FR-27, NFR-16) from
the dashboard.

Investigations:

A manager clicks "Investigate" on a row, and the API calls `ManualInvestigations.start()`. It
decides between three outcomes, in this order:

1. `running`: this item already has a run going, so we hand back that run. Two clicks, or two
   managers, never start two runs for the same item (SC-17).
2. `recent`: this item has a case file from the last 7 days, so we hand that back, unless the
   manager asked for a re-check.
3. `started`: otherwise we create a new run and start the investigator in the background. The
   API answers at once with the run number, and the dashboard watches the steps arrive.

At most 5 new runs start in any hour, the same cap as the live watcher. A sixth click gets
`TooManyRuns`, which the API turns into a polite "try again later".

Which agent runs follows the AGENT_MODE setting (T38): the team by default, or the single
investigator. Neither gets `run_sql`, which is for batch runs only (NFR-14).
"""

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine

from shrink.agent.client import ChatModel
from shrink.agent.investigate import load_subject
from shrink.agent.mode import agent_mode, investigator_for, run_kind
from shrink.agent.store import RunStore
from shrink.agent.watch import HourlyLimit

RECENT_DAYS = 7


class TooManyRuns(Exception):
    """The hourly cap is used up."""


@dataclass
class Started:
    run_id: int
    outcome: str  # started, running or recent


def in_a_thread(job: Callable[[], None]) -> None:
    """Run `job` in the background. A "daemon" thread does not stop the API from shutting down."""
    threading.Thread(target=job, daemon=True).start()


class ManualInvestigations:
    def __init__(
        self,
        engine: Engine,
        chat_factory: Callable[[], ChatModel],
        embedder_factory: Callable[[], Any] | None = None,
        limit: HourlyLimit | None = None,
        background: Callable[[Callable[[], None]], None] = in_a_thread,
        mode: str | None = None,
    ):
        self.engine = engine
        self.mode = agent_mode(mode)
        self.investigate = investigator_for(self.mode)
        self.chat_factory = chat_factory
        self.embedder_factory = embedder_factory
        self.limit = limit or HourlyLimit()
        self.background = background
        # A lock lets only one request at a time do the "is a run going? if not, start one"
        # check. Without it, two clicks at the same moment could both see "no run" and both
        # start one.
        self.lock = threading.Lock()

    def start(self, subject_type: str, subject_id: str, recheck: bool = False) -> Started:
        """Raises LookupError (or ValueError) for an unknown item, TooManyRuns over the cap."""
        subject, _ = load_subject(self.engine, subject_type, subject_id)
        store = RunStore(self.engine)
        with self.lock:
            if (run_id := store.open_run(subject)) is not None:
                return Started(run_id, "running")
            if not recheck and (run_id := store.latest_case_run(subject, RECENT_DAYS)):
                return Started(run_id, "recent")
            if not self.limit.allow():
                raise TooManyRuns(
                    f"{self.limit.most} investigations have already started in the last hour"
                )
            run_id = store.start_run(run_kind(self.mode), "manual", subject)
        self.background(lambda: self._run(subject.type, subject.id, run_id))
        return Started(run_id, "started")

    def _run(self, subject_type: str, subject_id: str, run_id: int) -> None:
        # Both investigators close the run themselves, even when the loop fails. This catches
        # anything that goes wrong before the loop starts, so a run is never left "running".
        try:
            self.investigate(
                self.engine,
                subject_type,
                subject_id,
                self.chat_factory(),
                trigger="manual",
                embedder_factory=self.embedder_factory,
                run_id=run_id,
            )
        except Exception as error:
            RunStore(self.engine).fail_run(run_id, f"{type(error).__name__}: {error}")


# ---- discovery (T39) -----------------------------------------------------------------------

DISCOVERIES_PER_DAY = 2


class ManualDiscoveries:
    """Start the explorer (Part D) from the dashboard's "Look for new patterns" button.

    Only one discovery run goes at a time: a second click gets the run already going (SC-18).
    At most 2 start from the dashboard in any 24 hours, because each one can take 20 minutes
    and 25 model calls (NFR-16). Unlike investigations, the explorer does get `run_sql`: it is
    a long background run, like a batch one (NFR-14's exception).
    """

    def __init__(
        self,
        engine: Engine,
        chat_factory: Callable[[], ChatModel],
        runner_factory: Callable[[], Any],
        per_day: int = DISCOVERIES_PER_DAY,
        background: Callable[[Callable[[], None]], None] = in_a_thread,
    ):
        self.engine = engine
        self.chat_factory = chat_factory
        self.runner_factory = runner_factory  # makes the SqlRunner, which needs Databricks
        self.per_day = per_day
        self.background = background
        self.lock = threading.Lock()

    def start(self) -> Started:
        """Raises TooManyRuns when the daily cap is used up."""
        store = RunStore(self.engine)
        with self.lock:
            if (run_id := store.open_discovery()) is not None:
                return Started(run_id, "running")
            if store.count_started("discovery", "manual") >= self.per_day:
                raise TooManyRuns(
                    f"{self.per_day} discovery runs have already started in the last 24 hours"
                )
            run_id = store.start_run("discovery", "manual")
        self.background(lambda: self._run(run_id))
        return Started(run_id, "started")

    def _run(self, run_id: int) -> None:
        from shrink.agent.discover import discover  # loads the backtest code only when needed

        try:
            discover(
                self.engine,
                self.chat_factory(),
                self.runner_factory(),
                trigger="manual",
                run_id=run_id,
            )
        except Exception as error:  # discover() closes the run itself; this is for anything else
            RunStore(self.engine).fail_run(run_id, f"{type(error).__name__}: {error}")
