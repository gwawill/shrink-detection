"""A manager's decision on the explorer's rules: adopt one, or retire it (T40: FR-29, NFR-17).

    proposed ──adopt──> adopted ──retire──> retired
                           ^                   │
                           └──────adopt────────┘

A rule can be adopted only if it is good enough and still safe:
- it was right at least 5 times out of 10 on the held-out period, the data the explorer never
  saw scores for (ADOPT_MIN_PRECISION);
- its SQL still passes the same check every rule had to pass when it was proposed (check_rule).

Adopting changes nothing by itself. From T41, daily detection runs every adopted rule. This is a
manager's action through the API, not an agent's, so the agents stay read-only (NFR-7).
"""

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine, select, update

from shrink.db.models import CandidateCheck

ADOPT_MIN_PRECISION = 0.5
PROPOSED, ADOPTED, RETIRED = "proposed", "adopted", "retired"


class WrongState(ValueError):
    """The rule is not in a state that allows this decision, e.g. retiring a proposed rule."""


class NotGoodEnough(ValueError):
    """The rule is too weak, or no longer safe, to adopt."""


def _load(engine: Engine, check_id: int) -> dict[str, Any]:
    with engine.connect() as connection:
        row = (
            connection.execute(
                select(CandidateCheck.__table__).where(CandidateCheck.check_id == check_id)
            )
            .mappings()
            .first()
        )
    if row is None:
        raise LookupError(f"no rule {check_id}")
    return dict(row)


def _decide(engine: Engine, check_id: int, status: str) -> dict[str, Any]:
    with engine.begin() as connection:
        connection.execute(
            update(CandidateCheck)
            .where(CandidateCheck.check_id == check_id)
            .values(status=status, decided_at=datetime.now(UTC))
        )
    return _load(engine, check_id)


def adopt(engine: Engine, check_id: int) -> dict[str, Any]:
    """Adopt a proposed or retired rule. Returns the rule as saved."""
    from shrink.agent.sql_check import check_rule  # loads sqlglot only when needed

    rule = _load(engine, check_id)
    if rule["status"] == ADOPTED:
        raise WrongState(f"rule {check_id} is already adopted")
    precision = rule["heldout_precision"]
    if precision is None or precision < ADOPT_MIN_PRECISION:
        shown = "not scored" if precision is None else f"right {round(precision * 10)} times"
        raise NotGoodEnough(
            f"rule {check_id} was {shown} out of 10 on later data; it needs at least "
            f"{round(ADOPT_MIN_PRECISION * 10)} to be adopted"
        )
    try:
        check_rule(rule["sql"])
    except ValueError as error:
        raise NotGoodEnough(
            f"rule {check_id} no longer passes the safety check: {error}"
        ) from error
    return _decide(engine, check_id, ADOPTED)


def retire(engine: Engine, check_id: int) -> dict[str, Any]:
    """Stop using an adopted rule. It stays saved, with its decision date."""
    rule = _load(engine, check_id)
    if rule["status"] != ADOPTED:
        raise WrongState(f"rule {check_id} is {rule['status']}, so there is nothing to stop")
    return _decide(engine, check_id, RETIRED)
