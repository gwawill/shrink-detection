"""Copy Databricks' finished tables into Supabase (plan section 2, point 4).

Each publish replaces the whole table inside one transaction, so the API never sees a
half-published mix of old and new rows. The tables are small (tens of findings, about a thousand
risk scores), so replacing everything is simple and fast.
"""

import math

import pandas as pd
from sqlalchemy import Engine, delete, func, insert, select

from shrink.db.models import Finding, RiskScore

FINDING_FIELDS = [
    column.name for column in Finding.__table__.columns if column.name != "published_at"
]
RISK_FIELDS = [
    column.name for column in RiskScore.__table__.columns if column.name != "published_at"
]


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


def publish(engine: Engine, findings: pd.DataFrame, risk_scores: pd.DataFrame) -> dict[str, int]:
    """Replace the findings and risk_scores tables. Returns the row counts now in Supabase."""
    with engine.begin() as connection:  # one transaction: all or nothing
        connection.execute(delete(Finding))
        if len(findings):
            connection.execute(insert(Finding), _records(findings, FINDING_FIELDS))
        connection.execute(delete(RiskScore))
        if len(risk_scores):
            connection.execute(insert(RiskScore), _records(risk_scores, RISK_FIELDS))
    return published_counts(engine)


def published_counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as connection:
        return {
            "findings": connection.scalar(select(func.count()).select_from(Finding)),
            "risk_scores": connection.scalar(select(func.count()).select_from(RiskScore)),
        }
