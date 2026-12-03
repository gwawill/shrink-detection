"""Mark every agent against the answer keys (specs/agent.md, section 6; T32).

    uv run python -m shrink.agent.check_agents            # run the agents, then mark them
    uv run python -m shrink.agent.check_agents --no-run   # only re-mark the last check runs

It prints PASS or FAIL for each success check, and reports the results as they are.

| Check | What it asks |
|-------|--------------|
| SC-7  | the investigator names the right pattern for at least 3 of the 4 planted scenarios |
| SC-8  | no agent run anywhere went over its limits |
| SC-10 | on a quiet product, the investigator says "unknown" or "low" confidence |
| SC-12 | the team gets at least as many right as the investigator, and is no more often
|       | confidently wrong (four planted products and three quiet ones) |
| SC-13 | in team runs, every objection got exactly one reply and none got a second |
| SC-14 | a discovery rule finds the secret scenario on held-out data (70% precision, half its
|       | lost money) |
| SC-15 | that same rule overlaps under 20% with the existing rules |

(SC-9 and SC-11 were checked by hand in T26 and T28: they need a live alert and a refused
query, not a marking script.)

The agents never see the answer keys. Only this script reads them, from data/generated.
"""

import argparse
import json
import time
from dataclasses import dataclass
from pathlib import Path

import pandas as pd
from dotenv import load_dotenv
from sqlalchemy import Engine, select

from shrink.agent.discover import LIMITS as DISCOVERY_LIMITS
from shrink.agent.discover import Explorer
from shrink.agent.investigate import LIMITS as INVESTIGATOR_LIMITS
from shrink.agent.team import TEAM_MODEL_CALLS, TEAM_SECONDS
from shrink.db.models import AgentRun, AgentStep, CandidateCheck, Investigation, RiskScore

DATA = Path("data/generated")
TRIGGER = "check"  # marks the runs this script starts, so --no-run can find them again
TIME_SLACK = 60  # a run may finish its last model call just after its time limit

EXPECTED_PATTERN = {
    "night_theft": "expensive_products",
    "fraudulent_adjustments": "employee_writeoffs",
    "transfer_leakage": "transfer_mismatch",
    "receiving_errors": "one_dock",
}


@dataclass
class Subject:
    label: str  # e.g. "S1 night_theft" or "quiet 1"
    warehouse_id: str
    product_id: str
    expected: str  # the pattern a right answer names; "unknown" for a quiet product

    @property
    def id(self) -> str:
        return f"{self.warehouse_id}:{self.product_id}"


@dataclass
class Mark:
    run_id: int | None
    status: str
    pattern: str | None
    confidence: str | None
    model_calls: int

    def right(self, subject: Subject) -> bool:
        if subject.expected == "unknown":
            return self.pattern == "unknown" or self.confidence == "low"
        return self.pattern == subject.expected

    def confidently_wrong(self, subject: Subject) -> bool:
        return self.confidence == "high" and not self.right(subject)


# ---- choosing the subjects ---------------------------------------------------------------


def load_keys(data: Path = DATA) -> tuple[dict, dict | None]:
    answer_key = json.loads((data / "answer_key.json").read_text(encoding="utf-8"))
    hidden_path = data / "hidden" / "answer_key_hidden.json"
    hidden = json.loads(hidden_path.read_text(encoding="utf-8")) if hidden_path.exists() else None
    return answer_key, hidden


def _units(incident: dict) -> int:
    if "units" in incident:
        return incident["units"]
    if "units_sent" in incident:
        return incident["units_sent"] - incident["units_received"]
    return incident["units_recorded"] - incident["units_arrived"]


def choose_subjects(answer_key: dict, hidden: dict | None, quiet_pool: pd.DataFrame) -> list:
    """One product per planted scenario (the one that lost the most units there), plus the three
    least risky products that no scenario touched. `quiet_pool` is risk_scores, riskiest first.
    """
    subjects, touched = [], set()
    for scenario in answer_key["scenarios"]:
        if scenario["type"] not in EXPECTED_PATTERN:
            continue  # S6 break-ins (T66): a security note explains them; not a case for the agents
        warehouse = scenario.get("warehouse_id") or scenario["from_warehouse_id"]
        units: dict[str, int] = {}
        for incident in scenario["incidents"]:
            units[incident["product_id"]] = units.get(incident["product_id"], 0) + _units(incident)
        product = max(sorted(units), key=units.get)
        subjects.append(
            Subject(
                f"{scenario['scenario_id']} {scenario['type']}",
                warehouse,
                product,
                EXPECTED_PATTERN[scenario["type"]],
            )
        )
    for scenario in answer_key["scenarios"] + (hidden or {}).get("scenarios", []):
        for warehouse in (
            scenario.get("warehouse_id"),
            scenario.get("from_warehouse_id"),
            scenario.get("to_warehouse_id"),
        ):
            if warehouse:
                touched |= {(warehouse, i["product_id"]) for i in scenario["incidents"]}
        # S6 names the warehouse on each incident instead.
        touched |= {
            (i["warehouse_id"], i["product_id"])
            for i in scenario["incidents"]
            if "warehouse_id" in i
        }
    pairs = zip(quiet_pool.warehouse_id, quiet_pool.product_id, strict=True)
    quiet = quiet_pool.loc[[pair not in touched for pair in pairs]]
    for n, row in enumerate(quiet.tail(3).itertuples(index=False), start=1):
        subjects.append(Subject(f"quiet {n}", row.warehouse_id, row.product_id, "unknown"))
    return subjects


# ---- running and reading ------------------------------------------------------------------


def latest_mark(engine: Engine, kind: str, subject: Subject) -> Mark | None:
    with engine.connect() as connection:
        row = connection.execute(
            select(
                AgentRun.run_id,
                AgentRun.status,
                AgentRun.model_calls,
                Investigation.pattern,
                Investigation.confidence,
            )
            .select_from(AgentRun.__table__.outerjoin(Investigation))
            .where(
                AgentRun.kind == kind,
                AgentRun.trigger == TRIGGER,
                AgentRun.subject_type == "risk_score",
                AgentRun.subject_id == subject.id,
            )
            .order_by(AgentRun.run_id.desc())
            .limit(1)
        ).first()
    if row is None:
        return None
    return Mark(row.run_id, row.status, row.pattern, row.confidence, row.model_calls)


def run_subjects(engine, subjects, chat, sql_runner, embedder_factory, log=print) -> None:
    from shrink.agent.investigate import investigate
    from shrink.agent.team import investigate_team

    for subject in subjects:
        for kind, run in (("single", investigate), ("team", investigate_team)):
            started = time.monotonic()
            run_id, _ = run(
                engine,
                "risk_score",
                subject.id,
                chat,
                trigger=TRIGGER,
                embedder_factory=embedder_factory,
                sql_runner=sql_runner,
            )
            log(f"  {subject.label:28} {kind:6} run {run_id}, {time.monotonic() - started:.0f} s")


# ---- the checks ---------------------------------------------------------------------------


def limit_breaches(engine: Engine) -> list[str]:
    """SC-8: every run, of every kind, ever saved."""
    caps = {
        "investigation": (
            INVESTIGATOR_LIMITS.rounds,
            INVESTIGATOR_LIMITS.tool_calls,
            INVESTIGATOR_LIMITS.model_calls,
            INVESTIGATOR_LIMITS.seconds,
        ),
        "team_investigation": (None, None, TEAM_MODEL_CALLS, TEAM_SECONDS),
        "discovery": (
            DISCOVERY_LIMITS.rounds,
            DISCOVERY_LIMITS.tool_calls,
            DISCOVERY_LIMITS.model_calls,
            DISCOVERY_LIMITS.seconds,
        ),
    }
    breaches = []
    with engine.connect() as connection:
        runs = connection.execute(select(AgentRun).where(AgentRun.finished_at.is_not(None))).all()
    for run in runs:
        rounds, tools, calls, seconds = caps.get(run.kind, (None, None, None, None))
        took = (run.finished_at - run.started_at).total_seconds()
        for name, value, cap in (
            ("rounds", run.rounds, rounds),
            ("tool calls", run.tool_calls, tools),
            ("model calls", run.model_calls, calls),
            ("seconds", took, seconds + TIME_SLACK if seconds else None),
        ):
            if cap is not None and value > cap:
                breaches.append(f"run {run.run_id} ({run.kind}): {name} {value:.0f} > {cap:.0f}")
    return breaches


def debate_counts(engine: Engine, run_ids: list[int]) -> tuple[int, int, int]:
    """SC-13 for the given team runs: (objections raised, objections that got exactly one
    reply, objections that got more than one)."""
    raised = answered = twice = 0
    with engine.connect() as connection:
        for run_id in run_ids:
            steps = connection.execute(
                select(AgentStep).where(AgentStep.run_id == run_id).order_by(AgentStep.step_id)
            ).all()
            reviews = [s for s in steps if s.tool_name == "submit_review" and s.kind == "result"]
            objections = len((reviews[-1].arguments or {}).get("objections", [])) if reviews else 0
            sent: dict[int, int] = {}
            for step in steps:
                if step.tool_name == "send_objection" and step.kind == "tool_call":
                    number = int((step.arguments or {}).get("number", 0))
                    sent[number] = sent.get(number, 0) + 1
            raised += objections
            answered += sum(1 for n in range(1, objections + 1) if sent.get(n) == 1)
            twice += sum(1 for count in sent.values() if count > 1)
    return raised, answered, twice


def mark_discovery(engine: Engine, hidden: dict | None, runner) -> tuple[list[str], dict]:
    """SC-14 and SC-15 on every saved candidate rule. Returns (report lines, best rule)."""
    if hidden is None:
        return ["No secret key in data/generated/hidden: run the generator with --with-hidden."], {}
    with engine.connect() as connection:
        rules = connection.execute(select(CandidateCheck)).all()
    if not rules:
        return ["No discovery rules saved yet: run uv run python -m shrink.agent.discover."], {}

    s5 = hidden["scenarios"][0]
    explorer = Explorer(runner)
    explorer.load_history()
    held = explorer.held_out
    in_held = [
        i for i in s5["incidents"] if held.start <= pd.Timestamp(i["time"]).date() <= held.end
    ]
    prices = _prices(runner)
    lost = {}
    for incident in in_held:
        value = prices.get(incident["product_id"], 0.0) * incident["units"]
        lost[incident["product_id"]] = lost.get(incident["product_id"], 0.0) + value
    total = sum(lost.values())

    lines, best = [], {}
    for rule in rules:
        try:
            flags = explorer.flags(rule.sql, held)
            flagged = set(zip(flags["warehouse_id"], flags["product_id"], strict=True))
            covered = sum(v for p, v in lost.items() if (s5["warehouse_id"], p) in flagged)
            share = covered / total if total else 0.0
        except Exception as error:  # a rule that no longer runs is marked, not fatal
            lines.append(f"rule {rule.check_id} {rule.name!r}: could not run ({error})")
            continue
        result = {
            "check_id": rule.check_id,
            "name": rule.name,
            "precision": rule.heldout_precision or 0.0,
            "overlap": rule.heldout_overlap if rule.heldout_overlap is not None else 1.0,
            "hidden_share": share,
            "flags_hidden_warehouse": any(w == s5["warehouse_id"] for w, _ in flagged),
        }
        result["sc14"] = (
            result["flags_hidden_warehouse"] and result["precision"] >= 0.7 and share >= 0.5
        )
        result["sc15"] = result["sc14"] and result["overlap"] < 0.2
        lines.append(
            f"rule {rule.check_id} {rule.name!r} (run {rule.run_id}): held-out precision "
            f"{result['precision']:.0%}, covers {share:.0%} of the secret scenario's held-out "
            f"loss, overlap {result['overlap']:.0%}"
        )
        if not best or (result["sc14"], share, result["precision"]) > (
            best["sc14"],
            best["hidden_share"],
            best["precision"],
        ):
            best = result
    return lines, best


def _prices(runner) -> dict[str, float]:
    _, rows, _ = runner.query("SELECT product_id, unit_price FROM bronze_products", row_limit=1000)
    return {product: float(price) for product, price in rows}


# ---- the report ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Mark every agent against the answer keys.")
    parser.add_argument("--no-run", action="store_true", help="only re-mark the last check runs")
    args = parser.parse_args(argv)
    load_dotenv()
    from shrink.agent.client import DatabricksToolChat
    from shrink.agent.investigate import default_embedder
    from shrink.agent.sql import SqlRunner
    from shrink.db.connection import make_engine

    engine, runner = make_engine(), SqlRunner()
    answer_key, hidden = load_keys()
    with engine.connect() as connection:
        pool = pd.DataFrame(
            connection.execute(
                select(RiskScore.warehouse_id, RiskScore.product_id).order_by(RiskScore.risk_rank)
            ).all(),
            columns=["warehouse_id", "product_id"],
        )
    subjects = choose_subjects(answer_key, hidden, pool)

    if not args.no_run:
        print(f"Running the investigator and the team on {len(subjects)} subjects...")
        run_subjects(engine, subjects, DatabricksToolChat(), runner, default_embedder)

    marks = {
        (s.label, k): latest_mark(engine, kind, s)
        for s in subjects
        for k, kind in (("single", "investigation"), ("team", "team_investigation"))
    }
    missing = [key for key, mark in marks.items() if mark is None]
    if missing:
        raise SystemExit(f"No check runs yet for {missing}; run without --no-run first.")

    print(f"\n{'subject':28} {'expected':20} {'single':32} {'team':32}")
    for s in subjects:
        cells = []
        for k in ("single", "team"):
            m = marks[(s.label, k)]
            verdict = "right" if m.right(s) else "WRONG"
            cells.append(f"{m.pattern or '-'}/{m.confidence or '-'} {verdict}"[:31])
        print(f"{s.label:28} {s.expected:20} {cells[0]:32} {cells[1]:32}")

    planted = [s for s in subjects if s.expected != "unknown"]
    quiet = [s for s in subjects if s.expected == "unknown"]

    def tally(k):
        right = sum(marks[(s.label, k)].right(s) for s in subjects)
        wrong_high = sum(marks[(s.label, k)].confidently_wrong(s) for s in subjects)
        calls = sum(marks[(s.label, k)].model_calls for s in subjects)
        return right, wrong_high, calls

    single, team = tally("single"), tally("team")
    print(
        f"\nsingle: {single[0]} of {len(subjects)} right, {single[1]} confidently wrong, "
        f"{single[2]} model calls"
    )
    print(
        f"team:   {team[0]} of {len(subjects)} right, {team[1]} confidently wrong, "
        f"{team[2]} model calls"
    )

    sc7_right = sum(marks[(s.label, "single")].right(s) for s in planted)
    breaches = limit_breaches(engine)
    team_runs = [marks[(s.label, "team")].run_id for s in subjects]
    raised, answered, twice = debate_counts(engine, team_runs)
    lines, best = mark_discovery(engine, hidden, runner)

    print("\nDiscovery rules:")
    for line in lines:
        print(f"  {line}")
    if breaches:
        print("\nLimit breaches:")
        for line in breaches:
            print(f"  {line}")

    checks = {
        f"SC-7  investigator names the right pattern for {sc7_right} of 4 planted scenarios "
        "(needs 3)": sc7_right >= 3,
        f"SC-8  no run went over its limits ({len(breaches)} breach(es))": not breaches,
        f"SC-10 investigator honest on quiet products "
        f"({sum(marks[(s.label, 'single')].right(s) for s in quiet)} of {len(quiet)})": all(
            marks[(s.label, "single")].right(s) for s in quiet
        ),
        f"SC-12 team at least as right ({team[0]} vs {single[0]}) and no more confidently "
        f"wrong ({team[1]} vs {single[1]})": team[0] >= single[0] and team[1] <= single[1],
        f"SC-13 every objection got exactly one reply ({answered} of {raised}; "
        f"{twice} got a second)": answered == raised and twice == 0,
        "SC-14 a discovery rule finds the secret scenario"
        + (f" (best: {best['name']!r})" if best else ""): bool(best) and best["sc14"],
        "SC-15 that rule overlaps under 20% with the existing rules": bool(best) and best["sc15"],
    }
    print()
    for name, passed in checks.items():
        print(f"{'PASS' if passed else 'FAIL'}  {name}")


if __name__ == "__main__":
    main()
