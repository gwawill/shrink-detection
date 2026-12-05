"""The shape of every API response. FastAPI uses these to check the data it sends and to build
the documentation page at /docs."""

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class FindingOut(BaseModel):
    finding_id: str
    level: str = Field(description="product, warehouse, employee, route, dock or rule (T41)")
    pattern: str
    warehouse_id: str | None
    product_id: str | None
    employee_id: str | None
    dock_id: str | None
    to_warehouse_id: str | None
    rules: str | None
    first_date: date | None
    last_date: date | None
    events: int | None
    units: int | None
    value: float | None
    anomaly_score: float | None
    evidence: str | None


class RiskScoreOut(BaseModel):
    warehouse_id: str
    product_id: str
    snapshot_date: date
    risk_score: float = Field(description="chance of 3+ units missing in the next 30 days")
    risk_rank: int
    model_version: str


class AlertOut(BaseModel):
    alert_id: int
    event_id: str
    event_time: datetime
    event_type: str
    warehouse_id: str
    product_id: str
    quantity: int
    risk_score: float
    model_version: str
    created_at: datetime


class PatternTotal(BaseModel):
    pattern: str
    findings: int
    units: int
    value: float


class SummaryOut(BaseModel):
    findings: int
    patterns: list[PatternTotal]
    alerts: int
    latest_alert_at: datetime | None
    riskiest: list[RiskScoreOut]


class TrendWeek(BaseModel):
    """One week of losses (F1): the total, and each warehouse's part of it."""

    week_start: date
    loss_units: int
    loss_value: float
    by_warehouse: dict[str, float] = Field(description="money lost that week, per warehouse")
    units_by_warehouse: dict[str, int] = Field(
        default_factory=dict, description="units missing that week, per warehouse (G1)"
    )


class TrendOut(BaseModel):
    """Losses week by week, oldest first (F1). Empty until the weekly losses are published."""

    weeks: list[TrendWeek]


class BrandOut(BaseModel):
    """The brand the dashboard wears (T42, FR-33)."""

    name: str
    mark: str = Field(description="one to three letters, shown when there is no logo")
    description: str
    tagline: str
    logo: str | None = Field(description="a path inside dashboard/public, or none")
    style: str = Field(description="the dashboard's look: default or athletic")
    colours: dict[str, str] = Field(description="accent, accent_2 and their _dark versions")


class ProductNameOut(BaseModel):
    name: str
    category: str
    style_code: str | None


class WarehouseNameOut(BaseModel):
    name: str
    city: str


class NamesOut(BaseModel):
    """Every product's and warehouse's name, by id, so the dashboard can show names next to
    ids (T45, FR-35)."""

    products: dict[str, ProductNameOut]
    warehouses: dict[str, WarehouseNameOut]


class AreaCrimeOut(BaseModel):
    """The real property-crime rate where a warehouse is (T63, FR-43): context, not a finding."""

    rate: float = Field(description="property crimes per 100,000 people in the city, for a year")
    us_rate: float = Field(description="the same rate for the whole US, that year")
    ratio_to_us: float = Field(description="rate divided by the US rate: 1.5 means 50% above")
    year: int
    agency: str = Field(description="the police department that reported the figures")
    source: str


class MapWarehouseOut(BaseModel):
    """One warehouse on the map (T52, FR-37)."""

    warehouse_id: str
    name: str | None
    city: str | None
    latitude: float | None = Field(description="empty if neither it nor its city is known")
    longitude: float | None
    location_from_city: bool = Field(
        False, description="the location is its city's, because none is published yet (T53)"
    )
    lost_value: float = Field(
        description="money lost: its pattern findings plus the product losses no pattern explains"
    )
    lost_units: int
    findings: int = Field(description="how many products came up short")
    patterns: list[str] = Field(description="loss patterns found at this warehouse")
    alerts: int = Field(description="live alerts")
    top_risk: float | None = Field(description="its highest risk score, if scored")
    # T60: ranking the sites by their estimated activity.
    weekly_visits: int | None = Field(None, description="average estimated visits per week")
    activity_rank: int | None = Field(None, description="1 = the busiest site")
    loss_per_1000_visits: float | None = Field(
        None, description="money lost divided by all its visits, times 1,000"
    )
    loss_rate_rank: int | None = Field(None, description="1 = the most lost per visit")
    # T63: the area around the site, from real FBI figures.
    area_crime: AreaCrimeOut | None = Field(None, description="empty if its city has no figures")
    area_reading: Literal["outside", "inside", "low"] | None = Field(
        None,
        description="outside: high loss per visit in one of the higher-crime areas; inside: high "
        "loss per visit in one of the lower-crime areas; low: low loss per visit",
    )


class MapRouteOut(BaseModel):
    """One transfer route between two warehouses (T52, FR-37)."""

    from_warehouse_id: str
    to_warehouse_id: str
    recent_transfers: int = Field(description="transfers on this route in the last 30 days")
    short: bool = Field(description="detection flagged this route for arriving short")
    short_transfers: int
    units_lost: int
    value_lost: float
    # T61: the real road between the two warehouses, as [[lat, lon], ...], and its length; empty
    # if no road route is saved for this pair (the map then draws a straight line).
    path: list[list[float]] | None = None
    road_km: float | None = None


class MapOut(BaseModel):
    warehouses: list[MapWarehouseOut]
    routes: list[MapRouteOut]


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500, examples=["Why is W3 losing stock?"])


class SourceOut(BaseModel):
    number: int
    kind: str
    source_id: str
    text: str


class RunOut(BaseModel):
    """One agent run, as listed on the Agents tab (specs/agent.md, section 1.3)."""

    run_id: int
    kind: str = Field(description="investigation, team_investigation or discovery")
    trigger: str = Field(description="batch, live or manual")
    subject_type: str | None = Field(description="alert, risk_score or finding")
    subject_id: str | None
    status: str = Field(description="running, finished, unfinished or failed")
    stop_reason: str | None
    rounds: int
    model_calls: int
    tool_calls: int
    error: str | None
    started_at: datetime
    finished_at: datetime | None
    # From the case file, when there is one, so the list can show them without opening a run.
    warehouse_id: str | None = None
    product_id: str | None = None
    pattern: str | None = None
    confidence: str | None = None


class StepOut(BaseModel):
    """One line of a run's timeline."""

    step_id: int
    run_id: int
    agent: str
    round: int
    kind: str = Field(description="tool_call, result, reminder or error")
    tool_name: str | None
    arguments: dict | None
    reason: str | None = Field(description="the agent's own one-sentence reason")
    result_summary: str | None
    result_rows: int | None
    created_at: datetime


class CaseOut(BaseModel):
    likely_cause: str
    pattern: str
    confidence: str
    confidence_reason: str | None
    evidence: list[str] | None
    next_action: str | None
    objections_answered: str | None


class CaseListOut(BaseModel):
    """One line of the Cases tab: the newest case file for one investigated subject."""

    run_id: int = Field(description="the run that wrote this case file")
    runs: int = Field(description="how many runs have written a case file for this subject")
    subject_type: str | None
    subject_id: str | None
    kind: str
    trigger: str
    status: str = Field(description="finished, or unfinished if it hit a limit first")
    finished_at: datetime | None
    warehouse_id: str | None
    product_id: str | None
    likely_cause: str
    pattern: str
    confidence: str
    next_action: str | None
    # The product's risk score today, if it is still in the risk table.
    risk_score: float | None = None
    risk_rank: int | None = None


class InvestigateIn(BaseModel):
    """Ask an agent to investigate one item (T34, FR-25)."""

    subject_type: Literal["alert", "risk_score", "finding"]
    subject_id: str = Field(min_length=1, examples=["W3:P153"])
    recheck: bool = Field(False, description="start a new run even if a recent case exists")


class InvestigateOut(BaseModel):
    run_id: int
    outcome: Literal["started", "running", "recent"] = Field(
        description="started: a new run; running: one was already going; recent: a case file "
        "from the last 7 days"
    )


class DiscoveryOut(BaseModel):
    """The answer to "Look for new patterns" (T39, FR-27)."""

    run_id: int
    outcome: Literal["started", "running"] = Field(
        description="started: a new discovery run; running: one was already going"
    )


class CheckOut(BaseModel):
    """A rule the discovery agent proposes, with its scores on both periods (T31)."""

    check_id: int
    name: str
    hypothesis: str
    sql: str
    dev_precision: float | None
    dev_explained_loss: float | None
    dev_overlap: float | None
    heldout_precision: float | None
    heldout_explained_loss: float | None
    heldout_overlap: float | None
    status: str = Field("proposed", description="proposed, adopted or retired (T40)")
    decided_at: datetime | None = None


class RunDetailOut(RunOut):
    case: CaseOut | None
    steps: list[StepOut]
    checks: list[CheckOut] = Field(default_factory=list, description="discovery runs only")


class AskOut(BaseModel):
    question: str
    answer: str
    dont_know: bool
    sources: list[SourceOut]
    cited: list[int] = Field(description="numbers of the sources the answer cites")
