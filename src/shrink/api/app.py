"""The FastAPI app: findings, risk scores, alerts, a summary, question answering, and the agents'
runs with their case files and timelines. It can also start an investigation (T34).

`create_app` takes the database engine, the question answerer and the investigation starter as
arguments, so the tests can give it a throwaway database and fakes. The real app (`app` at the
bottom) creates each on first use: the database connection is quick, but the answerer and the
starter load the embedding model, so that only happens when someone first needs it.
"""

import os
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from dataclasses import asdict
from functools import cache

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import Engine, case, func, make_url, select, true
from sqlalchemy.exc import OperationalError, ProgrammingError

from shrink.api.map_data import map_routes, map_warehouses
from shrink.api.schemas import (
    AlertOut,
    AskIn,
    AskOut,
    BrandOut,
    CaseListOut,
    CheckOut,
    DiscoveryOut,
    FindingOut,
    InvestigateIn,
    InvestigateOut,
    MapOut,
    NamesOut,
    PatternTotal,
    RiskScoreOut,
    RunDetailOut,
    RunOut,
    SourceOut,
    StepOut,
    SummaryOut,
    TrendOut,
    TrendWeek,
)
from shrink.brand import Brand, load_brand
from shrink.db.connection import warm_up
from shrink.db.models import (
    AgentRun,
    AgentStep,
    Alert,
    CandidateCheck,
    Finding,
    Investigation,
    Product,
    RiskScore,
    SiteActivity,
    Warehouse,
)

# Pattern-level findings first (they explain the "how"), then products by dollar value.
LEVEL_ORDER = case(
    {"warehouse": 0, "employee": 1, "route": 2, "dock": 3, "rule": 4, "product": 5},
    value=Finding.level,
    else_=6,
)

# The React dashboard's development server (T18) runs here; browsers only let a page on one
# address call an API on another when the API allows it (CORS).
DEFAULT_DASHBOARD_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]


def dashboard_origins() -> list[str]:
    configured = os.environ.get("DASHBOARD_ORIGINS", "")
    origins = [origin.strip().rstrip("/") for origin in configured.split(",") if origin.strip()]
    return origins or DEFAULT_DASHBOARD_ORIGINS

# G2: how many database connections the API keeps open, and how many more it may open for a
# moment when busy. Through Supabase's session pooler (port 5432, SUPABASE_DB_URL) all our
# programs together get 15 connections ("max clients reached" after that), and the alert
# consumer, the agents and the Databricks publish need some too, so the API stays at 10.
POOL_SIZE = 5
POOL_OVERFLOW = 5
# G2b: Supabase's transaction pooler (port 6543) allows far more connections, because it
# lends a real database connection only while one statement or transaction runs. When
# SUPABASE_API_DB_URL points there, the API keeps more open, so the overview's ten or so
# requests at once each find one ready.
TRANSACTION_POOL_SIZE = 10
TRANSACTION_POOL_OVERFLOW = 5
TRANSACTION_POOLER_PORT = 6543
CONNECT_TIMEOUT_S = 10


def create_app(
    get_engine: Callable[[], Engine],
    get_answerer: Callable[[], Callable[[str], object]],
    get_investigations: Callable[[], object] | None = None,
    get_discoveries: Callable[[], object] | None = None,
    get_brand: Callable[[], Brand] = load_brand,
    warm_pool: bool = False,
) -> FastAPI:
    """`get_engine()` returns the database engine; `get_answerer()` returns a function that
    turns a question into an `Answer`; `get_investigations()` returns a ManualInvestigations
    (T34) and `get_discoveries()` a ManualDiscoveries (T39); `get_brand()` returns the brand
    (T42). All are called when needed, not at start-up.

    G2: with `warm_pool`, the API fills its connection pool in the background as it starts, so
    the dashboard's first page load does not wait for connections. It does not delay the
    start: requests are answered straight away, as before."""

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        # A "lifespan" runs code when the API starts (before `yield`) and stops (after it).
        if warm_pool:
            app.state.warm_up = threading.Thread(
                target=lambda: warm_up(get_engine(), get_engine().pool.size()),
                name="warm-up",
                daemon=True,  # never keeps the API from shutting down
            )
            app.state.warm_up.start()
        yield

    app = FastAPI(
        lifespan=lifespan,
        title="Shrink Detection API",
        description="Where stock is lost, how, where it will be lost next, live alerts, and "
        "answers to questions in plain English.",
        version="0.1.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=dashboard_origins(),
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # F3: reads use the engine in "autocommit" mode. Supabase is about 0.3 seconds away, and a
    # normal connection wraps each query in BEGIN ... ROLLBACK: two extra round trips for
    # nothing, since these queries only read. Autocommit runs the query on its own, which
    # halves the time of every read. Writes (starting an investigation) keep the plain engine,
    # where "all or nothing" transactions matter.
    def reader() -> Engine:
        return get_engine().execution_options(isolation_level="AUTOCOMMIT")

    def rows(query, connection=None) -> list[dict]:
        if connection is not None:
            return [dict(row) for row in connection.execute(query).mappings()]
        with reader().connect() as own:
            return [dict(row) for row in own.execute(query).mappings()]

    @app.get("/health", tags=["status"])
    def health() -> dict:
        """Is the API up, and can it reach the database?"""
        with get_engine().connect() as connection:
            connection.execute(select(1))
        return {"status": "ok"}

    @app.get("/brand", response_model=BrandOut, tags=["status"])
    def brand():
        """The brand the dashboard wears: name, logo and colours (T42). Read from the
        gitignored brand.local.json on every call, so an edit shows after a page refresh."""
        return BrandOut(**asdict(get_brand()))

    @app.get("/names", response_model=NamesOut, tags=["status"])
    def names():
        """Every product's and warehouse's name, by id (T45). The dashboard loads this once and
        shows names next to ids. Empty until the publish step has copied the names."""
        with reader().connect() as connection:  # F3: one connection for both queries
            products = rows(
                select(Product.product_id, Product.name, Product.category, Product.style_code),
                connection,
            )
            warehouses = rows(
                select(Warehouse.warehouse_id, Warehouse.name, Warehouse.city), connection
            )
        return NamesOut(
            products={p.pop("product_id"): p for p in products},
            warehouses={w.pop("warehouse_id"): w for w in warehouses},
        )

    @app.get("/map", response_model=MapOut, tags=["detection"])
    def map_view():
        """Everything the dashboard's map needs (T52): each warehouse's place, losses, patterns,
        alerts and top risk, and each transfer route, with the ones that arrive short."""
        # F3: one connection for all of the map's queries, so the health check runs once.
        with reader().connect() as connection:
            return _map(connection)

    def _map(engine):
        warehouses = map_warehouses(engine)
        # T61: each route follows real roads between the two warehouses' map locations.
        locations = {
            w["warehouse_id"]: (w["latitude"], w["longitude"])
            for w in warehouses
            if w["latitude"] is not None and w["longitude"] is not None
        }
        return MapOut(warehouses=warehouses, routes=map_routes(engine, locations))

    @app.get("/findings", response_model=list[FindingOut], tags=["detection"])
    def findings(
        level: str | None = Query(None, description="e.g. product, dock, employee"),
        pattern: str | None = Query(None, description="e.g. one_dock, many_small_losses"),
        warehouse_id: str | None = None,
        limit: int = Query(100, ge=1, le=1000),
    ):
        """Where and how stock is lost: pattern findings first, then products by value.

        With `warehouse_id`, only that warehouse's findings; a transfer route counts at both of
        its ends (G3), as in /summary, so the route a warehouse's stock arrives on is listed."""
        query = select(Finding.__table__)
        for column, value in (("level", level), ("pattern", pattern)):
            if value:
                query = query.where(getattr(Finding, column) == value)
        if warehouse_id:
            query = query.where(
                (Finding.warehouse_id == warehouse_id) | (Finding.to_warehouse_id == warehouse_id)
            )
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
    def alerts(warehouse_id: str | None = None, limit: int = Query(50, ge=1, le=500)):
        """Live alerts from the stream, newest first; only one warehouse's if given (G1)."""
        query = select(Alert.__table__)
        if warehouse_id:
            query = query.where(Alert.warehouse_id == warehouse_id)
        query = query.order_by(Alert.created_at.desc(), Alert.alert_id.desc())
        return rows(query.limit(limit))

    @app.get("/summary", response_model=SummaryOut, tags=["status"])
    def summary(warehouse_id: str | None = None):
        """Headline numbers for the top of the dashboard; one warehouse's only, if given (G1).

        A finding belongs to the warehouse in its `warehouse_id`; for a transfer route that is
        the sending end, as in the overview's "Loss by warehouse" chart. G3b: a route does not
        also count where it arrives. Transfers record the units that arrived, so its loss is
        not in that warehouse's counts, and counting it there would add it twice across
        warehouses. With no warehouse, every finding counts once."""
        with reader().connect() as connection:  # F3: one connection for all five queries
            return _summary(connection, warehouse_id)

    def _summary(connection, warehouse_id=None):
        # A "where" clause that keeps one warehouse's rows, or everything when none is given.
        def only(column):
            return column == warehouse_id if warehouse_id else true()

        patterns = rows(
            select(
                Finding.pattern,
                func.count().label("findings"),
                func.coalesce(func.sum(Finding.units), 0).label("units"),
                func.coalesce(func.sum(Finding.value), 0.0).label("value"),
            )
            .where(Finding.level != "product", only(Finding.warehouse_id))
            .group_by(Finding.pattern)
            .order_by(func.sum(Finding.value).desc().nulls_last()),
            connection,
        )
        total = connection.scalar(
            select(func.count()).select_from(Finding).where(only(Finding.warehouse_id))
        )
        alert_count = connection.scalar(
            select(func.count()).select_from(Alert).where(only(Alert.warehouse_id))
        )
        latest = connection.scalar(
            select(func.max(Alert.created_at)).where(only(Alert.warehouse_id))
        )
        riskiest = rows(
            select(RiskScore.__table__)
            .where(only(RiskScore.warehouse_id))
            .order_by(RiskScore.risk_rank)
            .limit(5),
            connection,
        )
        return SummaryOut(
            findings=total,
            patterns=[PatternTotal(**p) for p in patterns],
            alerts=alert_count,
            latest_alert_at=latest,
            riskiest=riskiest,
        )

    @app.get("/trend", response_model=TrendOut, tags=["detection"])
    def trend():
        """Losses week by week, oldest first (F1): what the dashboard draws its trends from.

        Each week adds up the warehouses' losses that week, and keeps each warehouse's part.
        Weeks the pipeline has not filled in yet (an empty loss) are left out. Before migration
        0008 the columns do not exist; the list is then empty rather than an error, because
        trends are extra information and the rest of the dashboard should still load."""
        try:
            found = rows(
                select(
                    SiteActivity.week_start,
                    SiteActivity.warehouse_id,
                    SiteActivity.loss_units,
                    SiteActivity.loss_value,
                )
                .where(SiteActivity.loss_value.is_not(None))
                .order_by(SiteActivity.week_start, SiteActivity.warehouse_id)
            )
        except (ProgrammingError, OperationalError):
            found = []
        weeks: dict = {}
        for row in found:
            week = weeks.setdefault(
                row["week_start"],
                {
                    "week_start": row["week_start"],
                    "loss_units": 0,
                    "loss_value": 0.0,
                    "by_warehouse": {},
                    "units_by_warehouse": {},
                },
            )
            week["loss_units"] += row["loss_units"] or 0
            week["loss_value"] += row["loss_value"]
            week["by_warehouse"][row["warehouse_id"]] = round(row["loss_value"], 2)
            week["units_by_warehouse"][row["warehouse_id"]] = row["loss_units"] or 0
        return TrendOut(
            weeks=[
                TrendWeek(**{**week, "loss_value": round(week["loss_value"], 2)})
                for week in weeks.values()
            ]
        )

    # ---- agents (T27): runs, their case files and their timelines -------------------------

    # A run plus a few fields of its case file, if it has one. A LEFT OUTER JOIN keeps runs
    # that have no case file yet (still running, or unfinished without a result).
    run_list = select(
        AgentRun.__table__,
        Investigation.warehouse_id,
        Investigation.product_id,
        Investigation.pattern,
        Investigation.confidence,
    ).select_from(
        AgentRun.__table__.outerjoin(Investigation, Investigation.run_id == AgentRun.run_id)
    )

    @app.get("/runs", response_model=list[RunOut], tags=["agents"])
    def runs(
        kind: str | None = Query(None, description="e.g. investigation"),
        status: str | None = Query(None, description="e.g. running, finished"),
        limit: int = Query(50, ge=1, le=500),
    ):
        """Agent runs, newest first."""
        query = run_list
        if kind:
            query = query.where(AgentRun.kind == kind)
        if status:
            query = query.where(AgentRun.status == status)
        return rows(query.order_by(AgentRun.run_id.desc()).limit(limit))

    @app.get("/cases", response_model=list[CaseListOut], tags=["agents"])
    def cases(limit: int = Query(50, ge=1, le=500)):
        """The agents' results in one list: the newest case file for each subject they have
        investigated, next to that product's current risk score. Newest first."""
        # Step 1: for each subject, the newest run that produced a case file, and how many did.
        newest = (
            select(
                AgentRun.subject_type,
                AgentRun.subject_id,
                func.max(AgentRun.run_id).label("run_id"),
                func.count().label("runs"),
            )
            .join(Investigation, Investigation.run_id == AgentRun.run_id)
            .group_by(AgentRun.subject_type, AgentRun.subject_id)
            .subquery()
        )
        # Step 2: that run's case file, plus the risk score if the product still has one.
        query = (
            select(
                newest.c.run_id,
                newest.c.runs,
                newest.c.subject_type,
                newest.c.subject_id,
                AgentRun.kind,
                AgentRun.trigger,
                AgentRun.status,
                AgentRun.finished_at,
                Investigation.warehouse_id,
                Investigation.product_id,
                Investigation.likely_cause,
                Investigation.pattern,
                Investigation.confidence,
                Investigation.next_action,
                RiskScore.risk_score,
                RiskScore.risk_rank,
            )
            .select_from(newest)
            .join(AgentRun, AgentRun.run_id == newest.c.run_id)
            .join(Investigation, Investigation.run_id == newest.c.run_id)
            .outerjoin(
                RiskScore,
                (RiskScore.warehouse_id == Investigation.warehouse_id)
                & (RiskScore.product_id == Investigation.product_id),
            )
            .order_by(newest.c.run_id.desc())
        )
        return rows(query.limit(limit))

    @app.get("/runs/{run_id}", response_model=RunDetailOut, tags=["agents"])
    def run(run_id: int):
        """One run, with its case file (if any), the rules it proposed (discovery runs), and
        every step it has taken so far."""
        found = rows(run_list.where(AgentRun.run_id == run_id))
        if not found:
            raise HTTPException(status_code=404, detail=f"No run {run_id}")
        case_rows = rows(select(Investigation.__table__).where(Investigation.run_id == run_id))
        checks = rows(
            select(CandidateCheck.__table__)
            .where(CandidateCheck.run_id == run_id)
            .order_by(CandidateCheck.check_id)
        )
        return {
            **found[0],
            "case": case_rows[0] if case_rows else None,
            "steps": steps_after(run_id, 0),
            "checks": checks,
        }

    def steps_after(run_id: int, after: int) -> list[dict]:
        return rows(
            select(AgentStep.__table__)
            .where(AgentStep.run_id == run_id, AgentStep.step_id > after)
            .order_by(AgentStep.step_id)
        )

    @app.get("/runs/{run_id}/steps", response_model=list[StepOut], tags=["agents"])
    def run_steps(run_id: int, after: int = Query(0, ge=0, description="last step_id you have")):
        """Only the steps newer than `after`. The dashboard asks this every 2 seconds while a
        run is going, so each answer is small."""
        return steps_after(run_id, after)

    @app.post("/investigations", response_model=InvestigateOut, tags=["agents"])
    def start_investigation(body: InvestigateIn):
        """Ask the investigator to look at one item. Answers at once: with a run that is already
        going, with a case file from the last 7 days (unless `recheck`), or with a new run that
        works in the background. At most 5 new runs an hour (NFR-15)."""
        from shrink.agent.manual import TooManyRuns  # only this route needs the agent code

        if get_investigations is None:
            raise HTTPException(status_code=503, detail="Investigations are not set up here.")
        try:
            started = get_investigations().start(body.subject_type, body.subject_id, body.recheck)
        except (LookupError, ValueError) as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except TooManyRuns as error:
            # 429 means "too many requests": the standard answer for "slow down".
            raise HTTPException(
                status_code=429, detail=f"{error}. Please try again later."
            ) from error
        return InvestigateOut(run_id=started.run_id, outcome=started.outcome)

    @app.post("/discoveries", response_model=DiscoveryOut, tags=["agents"])
    def start_discovery():
        """Ask the explorer to look for a kind of loss the four rules miss. Answers at once with
        the run, new or already going. At most 2 new runs in 24 hours (NFR-16)."""
        from shrink.agent.manual import TooManyRuns

        if get_discoveries is None:
            raise HTTPException(status_code=503, detail="Discovery is not set up here.")
        try:
            started = get_discoveries().start()
        except TooManyRuns as error:
            raise HTTPException(
                status_code=429, detail=f"{error}. Please try again tomorrow."
            ) from error
        return DiscoveryOut(run_id=started.run_id, outcome=started.outcome)

    @app.post("/checks/{check_id}/adopt", response_model=CheckOut, tags=["agents"])
    def adopt_rule(check_id: int):
        """A manager adopts one of the explorer's rules, so daily detection runs it (T40).
        Only rules right at least 5 times out of 10 on later data, whose SQL is still safe."""
        from shrink.agent.rules import adopt

        return decide(adopt, check_id)

    @app.post("/checks/{check_id}/retire", response_model=CheckOut, tags=["agents"])
    def retire_rule(check_id: int):
        """Stop using an adopted rule (T40). It stays saved, marked retired."""
        from shrink.agent.rules import retire

        return decide(retire, check_id)

    def decide(action, check_id: int):
        from shrink.agent.rules import NotGoodEnough, WrongState

        try:
            return action(get_engine(), check_id)
        except LookupError as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except WrongState as error:  # 409 "conflict": the rule is not in the right state
            raise HTTPException(status_code=409, detail=str(error)) from error
        except NotGoodEnough as error:  # 422: understood, but the rule does not qualify
            raise HTTPException(status_code=422, detail=str(error)) from error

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

    from shrink.db.connection import database_url, make_engine, normalise_url

    load_dotenv()
    # G2b: the API may use its own address (the transaction pooler); other programs keep
    # SUPABASE_DB_URL. Without SUPABASE_API_DB_URL, nothing changes.
    own = os.environ.get("SUPABASE_API_DB_URL", "").strip()
    url = normalise_url(own) if own else database_url()
    transaction_mode = make_url(url).port == TRANSACTION_POOLER_PORT
    return make_engine(
        url,
        pool_size=TRANSACTION_POOL_SIZE if transaction_mode else POOL_SIZE,
        max_overflow=TRANSACTION_POOL_OVERFLOW if transaction_mode else POOL_OVERFLOW,
        connect_args={
            # G2: give up on a new connection after 10 seconds. Without a limit, a request
            # waits forever when Supabase is full, and enough waiting requests freeze the API.
            "connect_timeout": CONNECT_TIMEOUT_S,
            # G2b: psycopg turns a query it sees often into a "prepared statement" kept on the
            # database connection. The transaction pooler may hand the next query a different
            # connection, where it does not exist, so this is switched off.
            "prepare_threshold": None,
        },
    )


@cache
def _answerer():
    from shrink.rag.ask import make_answerer

    return make_answerer()


@cache
def _investigations():
    from shrink.agent.client import DatabricksToolChat
    from shrink.agent.investigate import default_embedder
    from shrink.agent.manual import ManualInvestigations

    # Load the embedding model once, the first time a run needs it, then reuse it.
    return ManualInvestigations(_engine(), DatabricksToolChat, cache(default_embedder))


@cache
def _discoveries():
    from shrink.agent.client import DatabricksToolChat
    from shrink.agent.manual import ManualDiscoveries
    from shrink.agent.sql import SqlRunner

    return ManualDiscoveries(_engine(), DatabricksToolChat, SqlRunner)


app = create_app(_engine, _answerer, _investigations, _discoveries, warm_pool=True)
