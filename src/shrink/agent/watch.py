"""The live trigger: investigate each new alert as it arrives (FR-16).

    uv run python -m shrink.agent.watch

Run it next to the live consumer. Every 5 seconds it asks Supabase for alerts it has not seen
yet, and starts one investigation per alert. It is a separate program on purpose: an
investigation takes tens of seconds, and doing it inside the Kafka consumer would hold up
scoring and break the 5-second goal (SC-4).

Two rules keep it cheap:
- It only looks at alerts that arrive after it starts. Older alerts are left alone.
- It starts at most 5 investigations in any hour (a "sliding window": the last 60 minutes,
  counted again at every alert). Alerts beyond that are skipped, and the watcher says so.
"""

import argparse
import time
from collections import deque
from collections.abc import Callable
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import Engine, func, select

from shrink.agent.client import ChatModel, DatabricksToolChat
from shrink.agent.investigate import default_embedder
from shrink.agent.mode import agent_mode, investigator_for
from shrink.db.models import Alert

POLL_SECONDS = 5
MAX_PER_HOUR = 5


class HourlyLimit:
    """Allows at most `most` starts in any 60 minutes."""

    def __init__(self, most: int = MAX_PER_HOUR, clock: Callable[[], float] = time.monotonic):
        self.most = most
        self.clock = clock
        self.starts: deque[float] = deque()

    def allow(self) -> bool:
        now = self.clock()
        while self.starts and now - self.starts[0] >= 3600:
            self.starts.popleft()  # older than an hour: no longer counts
        if len(self.starts) >= self.most:
            return False
        self.starts.append(now)
        return True


class Watcher:
    def __init__(
        self,
        engine: Engine,
        chat: ChatModel,
        embedder_factory: Callable[[], Any] | None = None,
        limit: HourlyLimit | None = None,
        log: Callable[[str], None] = print,
        mode: str | None = None,
    ):
        self.engine = engine
        self.chat = chat
        self.mode = agent_mode(mode)  # team or single (T38)
        self.investigate = investigator_for(self.mode)
        self.limit = limit or HourlyLimit()
        self.log = log
        # Load the embedding model once, up front, so the first live investigation is not
        # slowed down by it (SC-9: first step on screen within 15 seconds).
        embedder = embedder_factory() if embedder_factory else None
        self.embedder_factory = (lambda: embedder) if embedder is not None else None
        with engine.connect() as connection:
            self.last_seen = connection.scalar(select(func.max(Alert.alert_id))) or 0

    def new_alerts(self) -> list[int]:
        with self.engine.connect() as connection:
            return list(
                connection.scalars(
                    select(Alert.alert_id)
                    .where(Alert.alert_id > self.last_seen)
                    .order_by(Alert.alert_id)
                )
            )

    def check_once(self) -> list[tuple[int, str]]:
        """Handle every alert that arrived since the last check. Returns (alert_id, outcome)."""
        outcomes = []
        for alert_id in self.new_alerts():
            self.last_seen = alert_id
            if not self.limit.allow():
                self.log(f"alert {alert_id}: skipped, already {self.limit.most} this hour")
                outcomes.append((alert_id, "skipped"))
                continue
            self.log(f"alert {alert_id}: investigating")
            started = time.monotonic()
            run_id, result = self.investigate(
                self.engine,
                "alert",
                str(alert_id),
                self.chat,
                trigger="live",
                embedder_factory=self.embedder_factory,
            )
            status = result.status if result else "failed"
            pattern = (result.result or {}).get("pattern", "-") if result else "-"
            self.log(
                f"alert {alert_id}: {status}, pattern {pattern}, run {run_id}, "
                f"{time.monotonic() - started:.0f} s"
            )
            outcomes.append((alert_id, status))
        return outcomes

    def run(self, poll_seconds: float = POLL_SECONDS, sleep=time.sleep) -> None:
        self.log(
            f"Watching for alerts after id {self.last_seen}, every {poll_seconds:g} s, "
            f"mode {self.mode}."
        )
        while True:
            self.check_once()
            sleep(poll_seconds)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Investigate each new live alert.")
    parser.add_argument("--poll", type=float, default=POLL_SECONDS, help="seconds between checks")
    parser.add_argument("--per-hour", type=int, default=MAX_PER_HOUR)
    args = parser.parse_args(argv)
    load_dotenv()
    from shrink.db.connection import make_engine

    watcher = Watcher(
        make_engine(), DatabricksToolChat(), default_embedder, HourlyLimit(args.per_hour)
    )
    try:
        watcher.run(args.poll)
    except KeyboardInterrupt:
        print("Stopped.")


if __name__ == "__main__":
    main()
