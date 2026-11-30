"""Copy Databricks' finished tables into Supabase (plan section 2, point 4).

Each publish replaces the whole table inside one transaction, so the API never sees a
half-published mix of old and new rows. The tables are small (tens of findings, about a thousand
risk scores), so replacing everything is simple and fast.

Since T25 it can also copy the recent slice of history the investigator reads: the last 30 days
of Gold positions and of Silver events (without sales). See specs/agent.md, section 2.4.
"""

import math

import pandas as pd
from sqlalchemy import Engine, delete, func, insert, select

from shrink.db.models import (
    Finding,
    Product,
    RecentEvent,
    RecentPosition,
    RiskScore,
    SiteActivity,
    Warehouse,
)

FINDING_FIELDS = [
    column.name for column in Finding.__table__.columns if column.name != "published_at"
]
RISK_FIELDS = [
    column.name for column in RiskScore.__table__.columns if column.name != "published_at"
]
POSITION_FIELDS = [column.name for column in RecentPosition.__table__.columns]
EVENT_FIELDS = [column.name for column in RecentEvent.__table__.columns]
PRODUCT_FIELDS = [column.name for column in Product.__table__.columns]  # T45
WAREHOUSE_FIELDS = [column.name for column in Warehouse.__table__.columns]  # T45
SITE_ACTIVITY_FIELDS = [column.name for column in SiteActivity.__table__.columns]  # T60

# "The last 30 days" counts back from the newest event in Silver, not from today: the fake
# history ends in mid-2025, while live events arrive with today's date.
RECENT_DAYS = 30
# Sales are about 80% of all events and say little about shrink, so they stay in Databricks.
RECENT_SKIPPED_EVENT_TYPES = ("sold",)


def _records(frame: pd.DataFrame, fields: list[str]) -> list[dict]:
    """Rows as plain Python values; pandas' "no value" markers become None (SQL NULL)."""
    records = []
    for row in frame[fields].to_dict("records"):
        clean = {}
        for key, value in row.items():
            if value is None or value is pd.NA or value is pd.NaT:
                value = None
            elif isinstance(value, float) and math.isnan(value):
                value = None
            elif hasattr(value, "item"):  # numpy number -> Python number
                value = value.item()
            elif isinstance(value, pd.Timestamp):
                value = value.to_pydatetime()
            clean[key] = value
        records.append(clean)
    return records


def publish(
    engine: Engine,
    findings: pd.DataFrame,
    risk_scores: pd.DataFrame,
    recent_positions: pd.DataFrame | None = None,
    recent_events: pd.DataFrame | None = None,
    products: pd.DataFrame | None = None,
    warehouses: pd.DataFrame | None = None,
    site_activity: pd.DataFrame | None = None,
) -> dict[str, int]:
    """Replace the published tables. Returns the row counts now in Supabase.

    The recent tables, the name tables (T45) and the site activity (T60) are only replaced when
    they are given, so older callers keep working.
    """
    tables = [(Finding, findings, FINDING_FIELDS), (RiskScore, risk_scores, RISK_FIELDS)]
    if recent_positions is not None:
        tables.append((RecentPosition, recent_positions, POSITION_FIELDS))
    if recent_events is not None:
        tables.append((RecentEvent, recent_events, EVENT_FIELDS))
    if products is not None:
        tables.append((Product, products, PRODUCT_FIELDS))
    if warehouses is not None:
        tables.append((Warehouse, warehouses, WAREHOUSE_FIELDS))
    if site_activity is not None:
        tables.append((SiteActivity, site_activity, SITE_ACTIVITY_FIELDS))

    with engine.begin() as connection:  # one transaction: all or nothing
        for model, frame, fields in tables:
            connection.execute(delete(model))
            if len(frame):
                connection.execute(insert(model), _records(frame, fields))
    return published_counts(engine, [model for model, _, _ in tables])


def published_counts(engine: Engine, models=(Finding, RiskScore)) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            model.__tablename__: connection.scalar(select(func.count()).select_from(model))
            for model in models
        }
