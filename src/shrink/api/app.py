"""The FastAPI app: findings, risk scores, alerts, a summary, and question answering.

`create_app` takes the database engine and the question answerer as arguments, so the tests can
give it a throwaway database and a fake answerer. The real app (`app` at the bottom) creates
both on first use: the database connection is quick, but the answerer loads the embedding model,
so it only happens when someone first asks a question.
"""

from collections.abc import Callable
from functools import cache

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine, case, func, select

from shrink.api.schemas import (
    AlertOut,
    AskIn,
    AskOut,
    FindingOut,
    PatternTotal,
    RiskScoreOut,
    SourceOut,
    SummaryOut,
)
from shrink.db.models import Alert, Finding, RiskScore

# Pattern-level findings first (they explain the "how"), then products by dollar value.
LEVEL_ORDER = case(
    {"warehouse": 0, "employee": 1, "route": 2, "dock": 3, "product": 4},
    value=Finding.level,
    else_=5,
)

# The React dashboard's development server (T18) runs here; browsers only let a page on one
# address call an API on another when the API allows it (CORS).
DASHBOARD_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def create_app(
    get_engine: Callable[[], Engine],
    get_answerer: Callable[[], Callable[[str], object]],
) -> FastAPI:
    """`get_engine()` returns the database engine; `get_answerer()` returns a function that
    turns a question into an `Answer`. Both are called when needed, not at start-up."""
    app = FastAPI(
        title="Shrink Detection API",
        description="Where stock is lost, how, where it will be lost next, live alerts, and "
        "answers to questions in plain English.",
        version="0.1.0",
    )
    app.add_middleware(
        CORSMiddleware, allow_origins=DASHBOARD_ORIGINS, allow_methods=["*"], allow_headers=["*"]
    )

    def rows(query) -> list[dict]:
        with get_engine().connect() as connection:
            return [dict(row) for row in connection.execute(query).mappings()]

    @app.get("/health", tags=["status"])
    def health() -> dict:
        """Is the API up, and can it reach the database?"""
        with get_engine().connect() as connection:
            connection.execute(select(1))
        return {"status": "ok"}

    @app.get("/findings", response_model=list[FindingOut], tags=["detection"])
    def findings(
        level: str | None = Query(None, description="e.g. product, dock, employee"),
        pattern: str | None = Query(None, description="e.g. one_dock, expensive_products"),
        warehouse_id: str | None = None,
        limit: int = Query(100, ge=1, le=1000),
    ):
        """Where and how stock is lost: pattern findings first, then products by value."""
        query = select(Finding.__table__)
        for column, value in (
            ("level", level),
            ("pattern", pattern),
            ("warehouse_id", warehouse_id),
        ):
            if value:
                query = query.where(getattr(Finding, column) == value)
        query = query.order_by(LEVEL_ORDER, Finding.value.desc().nulls_last(), Finding.finding_id)
        return rows(query.limit(limit))

    @app.get("/findings/{finding_id}", response_model=FindingOut, tags=["detection"])
    def finding(finding_id: str):
        found = rows(select(Finding.__table__).where(Finding.finding_id == finding_id))
        if not found:
            raise HTTPException(status_code=404, detail=f"No finding {finding_id!r}")
        return found[0]

    @app.get("/risk-scores", response_model=list[RiskScoreOut], tags=["prediction"])
    def risk_scores(warehouse_id: str | None = None, limit: int = Query(20, ge=1, le=1000)):
        """Where stock will be lost next: the riskiest warehouse-and-product pairs first."""
        query = select(RiskScore.__table__)
        if warehouse_id:
            query = query.where(RiskScore.warehouse_id == warehouse_id)
        return rows(query.order_by(RiskScore.risk_rank).limit(limit))

    @app.get("/alerts", response_model=list[AlertOut], tags=["live"])
    def alerts(limit: int = Query(50, ge=1, le=500)):
        """Live alerts from the stream, newest first."""
        query = select(Alert.__table__).order_by(Alert.created_at.desc(), Alert.alert_id.desc())
        return rows(query.limit(limit))

    @app.get("/summary", response_model=SummaryOut, tags=["status"])
    def summary():
        """Headline numbers for the top of the dashboard."""
        patterns = rows(
            select(
                Finding.pattern,
                func.count().label("findings"),
                func.coalesce(func.sum(Finding.units), 0).label("units"),
                func.coalesce(func.sum(Finding.value), 0.0).label("value"),
            )
            .where(Finding.level != "product")
            .group_by(Finding.pattern)
            .order_by(func.sum(Finding.value).desc().nulls_last())
        )
        with get_engine().connect() as connection:
            total = connection.scalar(select(func.count()).select_from(Finding))
            alert_count = connection.scalar(select(func.count()).select_from(Alert))
            latest = connection.scalar(select(func.max(Alert.created_at)))
        riskiest = rows(select(RiskScore.__table__).order_by(RiskScore.risk_rank).limit(5))
        return SummaryOut(
            findings=total,
            patterns=[PatternTotal(**p) for p in patterns],
            alerts=alert_count,
            latest_alert_at=latest,
            riskiest=riskiest,
        )

    @app.post("/ask", response_model=AskOut, tags=["questions"])
    def ask_question(body: AskIn):
        """Answer a question in plain English, only from the data, with numbered sources."""
        answer = get_answerer()(body.question)
        return AskOut(
            question=answer.question,
            answer=answer.text,
            dont_know=answer.dont_know,
            sources=[SourceOut(**vars(source)) for source in answer.sources],
            cited=[source.number for source in answer.cited],
        )

    return app


@cache
def _engine() -> Engine:
    from dotenv import load_dotenv

    from shrink.db.connection import make_engine

    load_dotenv()
    return make_engine()


@cache
def _answerer():
    from shrink.rag.ask import make_answerer

    return make_answerer()


app = create_app(_engine, _answerer)
