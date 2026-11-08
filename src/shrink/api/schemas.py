"""The shape of every API response. FastAPI uses these to check the data it sends and to build
the documentation page at /docs."""

from datetime import date, datetime

from pydantic import BaseModel, Field


class FindingOut(BaseModel):
    finding_id: str
    level: str = Field(description="product, warehouse, employee, route or dock")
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


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500, examples=["Why is W3 losing stock?"])


class SourceOut(BaseModel):
    number: int
    kind: str
    source_id: str
    text: str


class AskOut(BaseModel):
    question: str
    answer: str
    dont_know: bool
    sources: list[SourceOut]
    cited: list[int] = Field(description="numbers of the sources the answer cites")
