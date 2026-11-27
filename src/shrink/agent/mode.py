"""Which agent investigates: the six-agent team or the single investigator (T38).

Every trigger (the daily batch, the live watcher and the dashboard's Investigate button) asks
this module which one to use, so one setting switches all of them:

    AGENT_MODE=team     the coordinator, four specialists and a critic, with a debate round
    AGENT_MODE=single   the one investigator (Part A), about 5 times cheaper and faster

The default is `team`. On the PC the setting lives in `.env`; on Databricks, `09_investigate`
has a `mode` box that does the same.
"""

import os
from collections.abc import Callable

AGENT_MODE_SETTING = "AGENT_MODE"
MODES = ("team", "single")
DEFAULT_MODE = "team"


def agent_mode(mode: str | None = None) -> str:
    """The mode to use: `mode` if given, else the AGENT_MODE setting, else the default."""
    chosen = (mode or os.environ.get(AGENT_MODE_SETTING, "")).strip().lower() or DEFAULT_MODE
    if chosen not in MODES:
        raise ValueError(f"{AGENT_MODE_SETTING} must be team or single, not {chosen!r}")
    return chosen


def run_kind(mode: str) -> str:
    """What the run is called in `agent_runs.kind`."""
    return "team_investigation" if agent_mode(mode) == "team" else "investigation"


def investigator_for(mode: str) -> Callable:
    """`investigate_team` or `investigate`. Both take the same arguments and save the same
    kind of case file."""
    if agent_mode(mode) == "team":
        from shrink.agent.team import investigate_team  # team.py imports investigate.py

        return investigate_team
    from shrink.agent.investigate import investigate

    return investigate
