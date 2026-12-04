"""The investigator's tools (specs/agent.md, section 2.4).

Every tool is a fixed query written by us (NFR-12). The model only fills in values, such as a
warehouse id or a number of days, and every value is checked *before* any query runs. A bad
value raises ValueError, which the loop hands back to the model as an error so it can try again.

All tools read Supabase only, so an investigation never wakes a Databricks cluster.

Every result starts with a label such as "[step 3]". The case file must cite these labels as
its evidence, and `submit_case` refuses a case that cites a step that never happened.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import Engine, case, func, or_, select

from shrink.agent.loop import Tool, ToolOutput
from shrink.db.models import Finding, RecentEvent, RecentPosition, RiskScore
from shrink.rag.search import search

MAX_ROWS = 20  # NFR-8: the most rows one tool result shows

PATTERNS = ("many_small_losses", "employee_writeoffs", "transfer_mismatch", "one_dock")
CASE_PATTERNS = (*PATTERNS, "unknown")
FINDING_PATTERNS = (*PATTERNS, "unexplained", "discovered")  # discovered: adopted rules, T41
CONFIDENCE = ("low", "medium", "high")
EVENT_TYPES = (
    "received",
    "shipped",
    "transferred_in",
    "transferred_out",
    "returned",
    "adjusted",
    "counted",
)
GROUP_BY = ("shift", "employee_id", "dock_id", "event_type", "date")

# T73: the tools whose result can be this product's own data. search_notes is left out on
# purpose: a search that names the product still returns notes about other products.
PRODUCT_DATA_TOOLS = ("list_findings", "stock_gaps", "event_breakdown", "run_sql")


# T73: added to an empty 30-day result for a product. A quiet loss can be older than that (S2
# wrote off its busiest product only twice in five months), and agents stopped at "nothing".
_OLDER_HISTORY = (
    "{what} in the last {days} days. Older history is not shown here: if you have run_sql, "
    "query silver_stock_events for this product before deciding."
)


@dataclass(frozen=True)
class ProductStep:
    """One step that read the subject product's own data and returned something (T73)."""

    tool: str
    text: str
    shows_loss: bool = False


_IDS = {
    "warehouse_id": (re.compile(r"W\d{1,2}"), "W3"),
    "product_id": (re.compile(r"P\d{3}"), "P042"),
    "employee_id": (re.compile(r"EMP\d{3}"), "EMP010"),
    "dock_id": (re.compile(r"W\d{1,2}-D\d{1,2}"), "W5-D2"),
}
# A citation is anything in square brackets that starts with "step": [step 3], and also the
# forms models often write, [step 1, step 2] and [steps 1, 2].
_CITATION = re.compile(r"\[\s*steps?\b([^\]]*)\]", re.IGNORECASE)


def cited_steps(claim: str) -> list[int]:
    """Every step number a claim cites, e.g. "x [step 1, step 3]" -> [1, 3]."""
    return [int(n) for group in _CITATION.findall(claim) for n in re.findall(r"\d+", group)]


# ---- value checks --------------------------------------------------------------------------


def check_id(name: str, value: Any) -> str:
    pattern, example = _IDS[name]
    text = str(value).strip().upper()
    if not pattern.fullmatch(text):
        raise ValueError(f"{name} must look like {example}, not {value!r}")
    return text


def check_choice(name: str, value: Any, choices: tuple[str, ...]) -> str:
    text = str(value).strip().lower()
    if text not in choices:
        raise ValueError(f"{name} must be one of {', '.join(choices)}, not {value!r}")
    return text


def check_days(value: Any, most: int = 30) -> int:
    try:
        days = int(value)
    except (TypeError, ValueError):
        raise ValueError(f"days must be a whole number from 1 to {most}, not {value!r}") from None
    if not 1 <= days <= most:
        raise ValueError(f"days must be from 1 to {most}, not {days}")
    return days


def _optional(name: str, value: Any) -> str | None:
    return None if value in (None, "") else check_id(name, value)


# ---- formatting results --------------------------------------------------------------------


def _value(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


def format_rows(rows: list[dict], total: int | None = None, empty: str = "No rows.") -> str:
    """Rows as short `name=value` lines, at most MAX_ROWS, saying how many were left out."""
    if not rows:
        return empty
    total = len(rows) if total is None else total
    lines = [
        "; ".join(f"{k}={_value(v)}" for k, v in row.items() if v is not None)
        for row in rows[:MAX_ROWS]
    ]
    if total > len(lines):
        lines.append(f"(showing the first {len(lines)} of {total})")
    return "\n".join(lines)


# ---- the tools -----------------------------------------------------------------------------


class InvestigatorTools:
    """The investigator's tools, bound to one database and one run.

    `embedder` is created only when `search_notes` is first used, because loading the embedding
    model takes a few seconds and many investigations never search the notes.
    """

    def __init__(
        self,
        engine: Engine,
        embedder_factory: Callable[[], Any] | None = None,
        product_id: str | None = None,
    ):
        self.engine = engine
        self.embedder_factory = embedder_factory
        self._embedder = None
        self.steps = 0  # how many results have been handed out, for the [step n] labels
        # T73: the subject's product, if it has one, and the steps that read that product's own
        # data and returned something: step number -> ProductStep.
        self.product_id = product_id
        self.product_steps: dict[int, ProductStep] = {}

    # Each method below is one tool. Values are checked first, then the query runs.

    def list_findings(
        self, warehouse_id=None, product_id=None, employee_id=None, dock_id=None, pattern=None
    ) -> ToolOutput:
        filters = []
        if warehouse := _optional("warehouse_id", warehouse_id):
            # A route finding is about two warehouses: match either end.
            filters.append(
                or_(Finding.warehouse_id == warehouse, Finding.to_warehouse_id == warehouse)
            )
        if product := _optional("product_id", product_id):
            # T73: with a warehouse, also the findings that have no product there (an employee,
            # a dock, a route, the whole warehouse). Hiding them meant agents never learned that
            # EMP010 was flagged. They explain the product only if its own data shows the link,
            # which check_product_link enforces.
            filters.append(
                or_(Finding.product_id == product, Finding.product_id.is_(None))
                if warehouse
                else Finding.product_id == product
            )
        if employee := _optional("employee_id", employee_id):
            filters.append(Finding.employee_id == employee)
        if dock := _optional("dock_id", dock_id):
            filters.append(Finding.dock_id == dock)
        if pattern not in (None, ""):
            filters.append(Finding.pattern == check_choice("pattern", pattern, FINDING_PATTERNS))
        columns = [
            Finding.finding_id,
            Finding.level,
            Finding.pattern,
            Finding.warehouse_id,
            Finding.to_warehouse_id,
            Finding.product_id,
            Finding.employee_id,
            Finding.dock_id,
            Finding.first_date,
            Finding.last_date,
            Finding.units,
            Finding.value,
            Finding.evidence,
        ]
        with self.engine.connect() as connection:
            total = connection.scalar(select(func.count()).select_from(Finding).where(*filters))
            rows = connection.execute(
                select(*columns)
                .where(*filters)
                .order_by(Finding.value.desc().nulls_last())
                .limit(MAX_ROWS)
            ).mappings()
            rows = [dict(row) for row in rows]
        text = format_rows(rows, total, "No findings match.")
        if product and warehouse and any(row["product_id"] is None for row in rows):
            text += (
                f"\nRows without a product_id are about the warehouse, an employee, a dock or a "
                f"route. They explain {product} only if {product}'s own data shows the link."
            )
        # For the product-link check: only the rows about the subject product are its own data,
        # whatever the filters were (a warehouse-wide list can include the product's finding).
        own = [row for row in rows if self.product_id and row["product_id"] == self.product_id]
        own_text = format_rows(own) if own else ""
        return ToolOutput(text, len(rows), f"{total} finding(s)", own_text=own_text)

    def get_risk_scores(self, warehouse_id=None, product_id=None) -> ToolOutput:
        filters = []
        if warehouse := _optional("warehouse_id", warehouse_id):
            filters.append(RiskScore.warehouse_id == warehouse)
        if product := _optional("product_id", product_id):
            filters.append(RiskScore.product_id == product)
        with self.engine.connect() as connection:
            pairs = connection.scalar(select(func.count()).select_from(RiskScore))
            total = connection.scalar(select(func.count()).select_from(RiskScore).where(*filters))
            rows = connection.execute(
                select(
                    RiskScore.warehouse_id,
                    RiskScore.product_id,
                    RiskScore.risk_score,
                    RiskScore.risk_rank,
                    RiskScore.snapshot_date,
                )
                .where(*filters)
                .order_by(RiskScore.risk_rank)
                .limit(MAX_ROWS)
            ).mappings()
            rows = [dict(row) for row in rows]
        text = f"Ranks are out of {pairs} warehouse-product pairs (1 = riskiest).\n"
        text += format_rows(rows, total, "No risk scores match.")
        return ToolOutput(text, len(rows), f"{total} risk score(s)")

    def stock_gaps(self, warehouse_id, product_id, days=30) -> ToolOutput:
        warehouse = check_id("warehouse_id", warehouse_id)
        product = check_id("product_id", product_id)
        days = check_days(days)
        with self.engine.connect() as connection:
            newest = connection.scalar(select(func.max(RecentPosition.date)))
            if newest is None:
                return ToolOutput("The recent_positions table is empty.", 0)
            since = newest - timedelta(days=days - 1)
            where = [
                RecentPosition.warehouse_id == warehouse,
                RecentPosition.product_id == product,
                RecentPosition.date >= since,
            ]
            totals = (
                connection.execute(
                    select(
                        *[
                            func.sum(getattr(RecentPosition, name)).label(name)
                            for name in (
                                "received",
                                "shipped",
                                "sold",
                                "returned",
                                "transferred_in",
                                "transferred_out",
                                "adjusted",
                                "gap_units",
                                "gap_value",
                            )
                        ],
                        func.count(RecentPosition.counted).label("count_days"),
                    ).where(*where)
                )
                .mappings()
                .one()
            )
            # Only the interesting days: counts (where gaps are found) and manual adjustments.
            rows = connection.execute(
                select(
                    RecentPosition.date,
                    RecentPosition.counted,
                    RecentPosition.gap_units,
                    RecentPosition.gap_value,
                    RecentPosition.adjusted,
                    RecentPosition.returned,
                )
                .where(*where)
                .where(or_(RecentPosition.counted.is_not(None), RecentPosition.adjusted != 0))
                .order_by(RecentPosition.date)
            ).mappings()
            rows = [dict(row) for row in rows]
        if totals["received"] is None:  # a SUM over no rows is NULL: the pair has no days
            return ToolOutput(f"No recent positions for {warehouse} {product}.", 0)
        summary = (
            f"{warehouse} {product}, {since} to {newest}: "
            + ", ".join(f"{k}={_value(v)}" for k, v in totals.items() if v is not None)
            + " (gap = expected minus counted; positive means stock is missing)"
        )
        text = summary + "\nCount and adjustment days:\n" + format_rows(rows, empty="None.")
        gap = totals["gap_units"] or 0
        if gap <= 0:
            text += "\n" + _OLDER_HISTORY.format(what="No stock went missing", days=days)
        return ToolOutput(
            text, len(rows), f"{gap} units missing over {days} days", shows_loss=gap > 0
        )

    def event_breakdown(
        self, warehouse_id, group_by, product_id=None, event_type=None, days=30
    ) -> ToolOutput:
        warehouse = check_id("warehouse_id", warehouse_id)
        group_by = check_choice("group_by", group_by, GROUP_BY)
        product = _optional("product_id", product_id)
        kind = (
            None
            if event_type in (None, "")
            else check_choice("event_type", event_type, EVENT_TYPES)
        )
        days = check_days(days)

        group = (
            func.date(RecentEvent.event_time)
            if group_by == "date"
            else getattr(RecentEvent, group_by)
        ).label(group_by)
        keys = [group]
        if kind is None and group_by != "event_type":
            keys.append(RecentEvent.event_type)  # never add up receipts and write-offs together
        # A count event's quantity is the stock counted, not a movement, so it is not added up.
        units = func.sum(
            case((RecentEvent.event_type == "counted", None), else_=func.abs(RecentEvent.quantity))
        ).label("units")

        with self.engine.connect() as connection:
            newest = connection.scalar(select(func.max(RecentEvent.event_time)))
            if newest is None:
                return ToolOutput("The recent_events table is empty.", 0)
            where = [
                RecentEvent.warehouse_id == warehouse,
                RecentEvent.event_time > newest - timedelta(days=days),
            ]
            if product:
                where.append(RecentEvent.product_id == product)
            if kind:
                where.append(RecentEvent.event_type == kind)
            grouped = (
                select(*keys, func.count().label("events"), units)
                .where(*where)
                .group_by(*keys)
                .subquery()
            )
            total_groups = connection.scalar(select(func.count()).select_from(grouped))
            all_events = connection.scalar(select(func.sum(grouped.c.events))) or 0
            rows = connection.execute(
                select(grouped).order_by(grouped.c.events.desc()).limit(MAX_ROWS)
            ).mappings()
            rows = [
                {**row, "share": f"{row['events'] / all_events:.0%}" if all_events else None}
                for row in rows
            ]
        scope = " ".join(x for x in (warehouse, product, kind) if x)
        text = (
            f"Events at {scope}, last {days} days (sales not included), by {group_by}. "
            "share = this group's part of all these events.\n"
            + format_rows(rows, total_groups, "No events match.")
        )
        if product and not all_events:
            text += "\n" + _OLDER_HISTORY.format(what="Nothing matched", days=days)
        return ToolOutput(text, len(rows), f"{all_events} events in {total_groups} group(s)")

    def search_notes(self, query, warehouse_id=None) -> ToolOutput:
        query = str(query).strip()
        if not 3 <= len(query) <= 200:
            raise ValueError("query must be 3 to 200 characters")
        warehouse = _optional("warehouse_id", warehouse_id)
        if self.embedder_factory is None:
            raise ValueError("searching the notes is not available in this run")
        if self._embedder is None:
            self._embedder = self.embedder_factory()
        hits = search(self.engine, self._embedder, query, k=5, warehouse_id=warehouse)
        rows = [
            {
                "source": f"{hit['source_type']} {hit['source_id']}",
                "warehouse": hit["warehouse_id"],
                "date": hit["chunk_date"],
                "text": hit["content"][:300],
            }
            for hit in hits
        ]
        summary = f"{len(rows)} note(s), closest: {rows[0]['source']}" if rows else "no notes"
        return ToolOutput(format_rows(rows, empty="No notes found."), len(rows), summary)

    def check_case(
        self, likely_cause, pattern, confidence, confidence_reason, evidence, next_action
    ) -> None:
        """submit_case's check: a case must be complete, and cite only steps that happened."""
        for name, value in (
            ("likely_cause", likely_cause),
            ("confidence_reason", confidence_reason),
            ("next_action", next_action),
        ):
            if not str(value).strip():
                raise ValueError(f"{name} is empty")
        check_choice("pattern", pattern, CASE_PATTERNS)
        check_choice("confidence", confidence, CONFIDENCE)
        if not isinstance(evidence, list) or not evidence:
            raise ValueError("evidence must be a list of claims, each citing [step n]")
        for claim in evidence:
            cited = cited_steps(str(claim))
            if not cited:
                raise ValueError(f"this claim cites no step: {claim!r}")
            made_up = [n for n in cited if not 1 <= n <= self.steps]
            if made_up:
                raise ValueError(
                    f"step(s) {made_up} do not exist; you have steps 1 to {self.steps}"
                )
        self.check_product_link(check_choice("pattern", pattern, CASE_PATTERNS), evidence)

    # ---- the product-link check (T73) ------------------------------------------------------

    def _about_product(self, values: dict) -> bool:
        """Did this tool call read the subject product's own data?"""
        if not self.product_id:
            return False
        if str(values.get("product_id") or "").strip().upper() == self.product_id:
            return True
        query = values.get("query")  # run_sql: the product named in the SQL itself
        return isinstance(query, str) and bool(
            re.search(rf"\b{self.product_id}\b", query, re.IGNORECASE)
        )

    def _flagged(self, column, pattern: str) -> set[str]:
        """The employees or docks that detection flagged with `pattern`, at any warehouse."""
        with self.engine.connect() as connection:
            values = connection.scalars(
                select(column).where(Finding.pattern == pattern, column.is_not(None))
            )
            return {value for value in values if value}

    @staticmethod
    def _shows_link(pattern: str, step: ProductStep, names: set[str], strict: bool = False):
        """Whether one step of the product's own data shows the link for `pattern`. `names` are
        the flagged employees or docks. With `strict`, a query counts only if its text shows
        the link, because we cannot tell what a query's numbers mean."""
        if pattern in ("employee_writeoffs", "one_dock"):
            return any(name in step.text for name in names)
        query = step.tool == "run_sql" and not strict
        if pattern == "many_small_losses":
            return step.shows_loss or query or "many_small_losses" in step.text
        # transfer_mismatch. Not stock_gaps: its totals always name the transfer columns, even
        # when they are zero, so the word alone proved nothing (found in T75).
        events = step.tool == "event_breakdown" and "transferred" in step.text
        return query or events or "transfer_mismatch" in step.text

    def check_product_link(self, pattern: str, evidence: list) -> None:
        """For a product, naming a pattern needs a cited step from that product's own data that
        shows the link. A warehouse-wide note or finding is not enough: that is how a clean
        product at W2 got blamed on the S2 fraudster. Raises ValueError, which goes back to the
        agent so it can look again or answer "unknown"."""
        if not self.product_id or pattern == "unknown":
            return
        cited = {n for claim in evidence for n in cited_steps(str(claim))}
        names: set[str] = set()
        if pattern == "employee_writeoffs":
            names = self._flagged(Finding.employee_id, pattern)
            needs = "a write-off of it by an employee with an employee_writeoffs finding"
        elif pattern == "one_dock":
            names = self._flagged(Finding.dock_id, pattern)
            needs = "a delivery of it through a dock with a one_dock finding"
        elif pattern == "many_small_losses":
            needs = "stock of it missing at a count, or its own many_small_losses finding"
        else:  # transfer_mismatch
            needs = "transfers of it"
        ok = any(
            self._shows_link(pattern, self.product_steps[n], names)
            for n in cited
            if n in self.product_steps
        )
        if not ok:
            product = self.product_id
            # T75: name the steps that clearly show the link, so the agent cites them instead of
            # giving up (run 179). Only clear links are named: a query counts when cited, but
            # pointing a quiet product at one would push it towards a wrong answer.
            linking = [
                n
                for n, step in sorted(self.product_steps.items())
                if self._shows_link(pattern, step, names, strict=True)
            ]
            own = ", ".join(str(n) for n in sorted(self.product_steps))
            if linking:
                hint = (
                    f"Step(s) {', '.join(str(n) for n in linking)} show this link in "
                    f"{product}'s own data: cite them."
                )
            elif own:
                hint = f"Steps {own} read {product}'s own data: if one shows the link, cite it."
            else:
                hint = (
                    f"No step has read {product}'s own data yet: look with stock_gaps or "
                    f"event_breakdown for {product}, or run_sql over its whole history."
                )
            raise ValueError(
                f"pattern {pattern} needs evidence from {product}'s own data: cite a step that "
                f"shows {needs}. Steps about the warehouse, other products or notes do not count. "
                f"{hint} If {product}'s own data shows no such link, use pattern "
                '"unknown" with confidence "low".'
            )

    # ---- the list the model sees -----------------------------------------------------------

    def numbered(self, run: Callable[..., ToolOutput]) -> Callable[..., ToolOutput]:
        """Wrap a tool so its result starts with the next [step n] label. Also notes the steps
        that read the subject product's own data (T73)."""
        tool = getattr(run, "__name__", "")

        def labelled(**values):
            output = run(**values)
            self.steps += 1
            if output.own_text is not None:  # the tool picked out the product's rows itself
                own, about = output.own_text, bool(output.own_text)
            else:
                own, about = output.text, self._about_product(values)
            if tool in PRODUCT_DATA_TOOLS and output.rows and about:
                self.product_steps[self.steps] = ProductStep(tool, own, output.shows_loss)
            label = f"[step {self.steps}]"
            return ToolOutput(
                f"{label} {output.text}", output.rows, f"{label} {output.summary or ''}".strip()
            )

        return labelled

    def tools(self, search: bool = True) -> list[Tool]:
        def text(description):
            return {"type": "string", "description": description}

        warehouse = text("A warehouse id such as W3.")
        product = text("A product id such as P042.")
        days = {"type": "integer", "description": "How many days back to look, 1 to 30."}
        tools = [
            Tool(
                "list_findings",
                "Shrink findings from the detection rules, biggest loss first. Filter by any "
                "of the values; leave out the ones you do not need.",
                {
                    "warehouse_id": warehouse,
                    "product_id": product,
                    "employee_id": text("An employee id such as EMP010."),
                    "dock_id": text("A dock id such as W5-D2."),
                    "pattern": {"type": "string", "enum": list(FINDING_PATTERNS)},
                },
                run=self.numbered(self.list_findings),
            ),
            Tool(
                "get_risk_scores",
                "Predicted risk of shrink in the next 30 days, per warehouse and product, "
                "riskiest first.",
                {"warehouse_id": warehouse, "product_id": product},
                run=self.numbered(self.get_risk_scores),
            ),
            Tool(
                "stock_gaps",
                "For one warehouse and product: movement totals and the gap found at each "
                "stock count over recent days, plus days with manual adjustments.",
                {"warehouse_id": warehouse, "product_id": product, "days": days},
                required=["warehouse_id", "product_id"],
                run=self.numbered(self.stock_gaps),
            ),
            Tool(
                "event_breakdown",
                "Recent stock events at one warehouse (sales not included), counted and "
                "added up per group: per shift, employee, dock, event type or date. Use it to "
                "see whether something is concentrated on one shift, person or dock.",
                {
                    "warehouse_id": warehouse,
                    "group_by": {"type": "string", "enum": list(GROUP_BY)},
                    "product_id": product,
                    "event_type": {"type": "string", "enum": list(EVENT_TYPES)},
                    "days": days,
                },
                required=["warehouse_id", "group_by"],
                run=self.numbered(self.event_breakdown),
            ),
        ]
        if search:
            tools.append(
                Tool(
                    "search_notes",
                    "Search incident reports and procedure documents by meaning.",
                    {"query": text("A short search phrase."), "warehouse_id": warehouse},
                    required=["query"],
                    run=self.numbered(self.search_notes),
                )
            )
        tools.append(
            Tool(
                "submit_case",
                "Finish the investigation with your case file.",
                {
                    "likely_cause": text("Two to four plain sentences."),
                    "pattern": {"type": "string", "enum": list(CASE_PATTERNS)},
                    "confidence": {"type": "string", "enum": list(CONFIDENCE)},
                    "confidence_reason": text("One sentence: why this confidence."),
                    "evidence": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Claims, each citing the steps it rests on, like "
                        "'41 of 47 missing units were on the night shift [step 3]'.",
                    },
                    "next_action": text("One concrete thing a person should do next."),
                },
                required=[
                    "likely_cause",
                    "pattern",
                    "confidence",
                    "confidence_reason",
                    "evidence",
                    "next_action",
                ],
                run=self.check_case,
                finishing=True,
            )
        )
        return tools
