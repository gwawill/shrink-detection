"""Tests for the SQL tool's safety check and its runner (T28), without a real warehouse."""

from types import SimpleNamespace

import pytest
from databricks.sdk.service.sql import StatementState

from shrink.agent.fake import FakeChat, call
from shrink.agent.sql import MAX_ROWS, SqlRunner, ask, check_sql

# ---- layer 1: harmful queries are refused before they run (SC-11) --------------------------


@pytest.mark.parametrize(
    "sql, reason",
    [
        ("DROP TABLE gold_risk_scores", "only SELECT"),
        ("UPDATE gold_risk_scores SET risk_score = 0", "only SELECT"),
        ("DELETE FROM silver_stock_events", "only SELECT"),
        ("INSERT INTO gold_shrink_findings SELECT * FROM gold_shrink_findings", "only SELECT"),
        ("SELECT 1; DROP TABLE gold_risk_scores", "exactly one statement"),
        ("SELECT * FROM silver_quarantine", "not allowed"),
        ("SELECT * FROM workspace.other_schema.secrets", "only tables in shrink_poc"),
        ("SELECT * FROM samples.nyctaxi.trips", "catalog"),
        ("SELECT * FROM read_files('/Volumes/workspace/shrink_poc/raw/answer_key.json')", "files"),
        (
            "SELECT * FROM parquet.`/Volumes/workspace/shrink_poc/raw/x`",
            "only tables in shrink_poc",
        ),
        ("SELECT * FROM json.`dbfs:/tmp/x`", "only tables in shrink_poc"),
        (
            "SELECT * FROM gold_risk_scores WHERE product_id IN "
            "(SELECT * FROM read_files('/Volumes/x'))",
            "files",
        ),
        ("SELEC * FROM gold_risk_scores", "could not be read"),
    ],
)
def test_harmful_queries_are_refused(sql, reason):
    with pytest.raises(ValueError, match=reason):
        check_sql(sql)


def test_a_normal_query_gets_a_limit():
    checked = check_sql(
        "SELECT warehouse_id, SUM(gap_value) AS lost FROM gold_daily_position "
        "WHERE date BETWEEN '2025-05-01' AND '2025-05-31' GROUP BY warehouse_id ORDER BY lost DESC"
    )
    assert checked.endswith(f"LIMIT {MAX_ROWS}")


def test_an_existing_limit_is_kept():
    assert check_sql("SELECT * FROM gold_risk_scores LIMIT 5").endswith("LIMIT 5")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM workspace.shrink_poc.gold_risk_scores",
        "SELECT * FROM shrink_poc.gold_shrink_findings",
        "WITH w AS (SELECT warehouse_id FROM bronze_warehouses) SELECT * FROM w",
        "SELECT e.employee_id, COUNT(*) FROM silver_stock_events e "
        "JOIN bronze_employees b ON e.employee_id = b.employee_id GROUP BY e.employee_id",
        "SELECT product_id FROM gold_risk_scores UNION SELECT product_id FROM bronze_products",
    ],
)
def test_safe_queries_pass(sql):
    check_sql(sql)


# ---- the runner, against a fake warehouse --------------------------------------------------


def fake_client(columns, rows, state=StatementState.SUCCEEDED, error=None):
    sent = []

    def execute_statement(**kwargs):
        sent.append(kwargs)
        return SimpleNamespace(
            status=SimpleNamespace(
                state=state, error=SimpleNamespace(message=error) if error else None
            ),
            manifest=SimpleNamespace(
                schema=SimpleNamespace(columns=[SimpleNamespace(name=c) for c in columns]),
                total_row_count=len(rows),
            ),
            result=SimpleNamespace(data_array=rows),
        )

    client = SimpleNamespace(
        statement_execution=SimpleNamespace(execute_statement=execute_statement)
    )
    return client, sent


def test_run_sql_checks_then_runs_and_formats():
    client, sent = fake_client(["warehouse_id", "lost"], [["W3", "52000.5"], ["W5", "31000"]])
    runner = SqlRunner(client, warehouse_id="wh1")
    output = runner.run_sql(
        "SELECT warehouse_id, SUM(gap_value) lost FROM gold_daily_position GROUP BY 1"
    )
    assert "warehouse_id=W3; lost=52000.5" in output.text
    assert output.rows == 2
    assert sent[0]["warehouse_id"] == "wh1"
    assert sent[0]["catalog"] == "workspace" and sent[0]["schema"] == "shrink_poc"
    assert sent[0]["statement"].endswith(f"LIMIT {MAX_ROWS}")  # the checked query ran


def test_a_refused_query_never_reaches_the_warehouse():
    client, sent = fake_client([], [])
    with pytest.raises(ValueError):
        SqlRunner(client, warehouse_id="wh1").run_sql("DROP TABLE gold_risk_scores")
    assert sent == []


def test_a_failed_query_returns_the_error_text():
    client, _ = fake_client([], [], StatementState.FAILED, "UNRESOLVED_COLUMN: lost_value")
    with pytest.raises(ValueError, match="UNRESOLVED_COLUMN"):
        SqlRunner(client, warehouse_id="wh1").run_sql("SELECT lost_value FROM gold_risk_scores")


def test_describe_tables_lists_allowed_tables_with_columns_once():
    client, sent = fake_client(
        ["table_name", "column_name", "data_type"],
        [["gold_risk_scores", "risk_score", "DOUBLE"], ["gold_risk_scores", "risk_rank", "INT"]],
    )
    runner = SqlRunner(client, warehouse_id="wh1")
    text = runner.describe_tables().text
    assert "gold_risk_scores: one warehouse + product" in text
    assert "columns: risk_score double, risk_rank int" in text
    runner.describe_tables()
    assert len(sent) == 1  # read from the catalog once, then remembered


def test_the_analyst_agent_fixes_a_failed_query():
    """SC-11's shape, with a fake model: a failed query comes back as an error, the agent
    fixes it, and answers from the result."""
    client, _ = fake_client(["warehouse_id", "lost"], [["W3", "52000"]])
    runner = SqlRunner(client, warehouse_id="wh1")
    chat = FakeChat(
        [
            call("run_sql", query="DELETE FROM gold_daily_position", reason="oops"),
            call(
                "run_sql",
                query="SELECT warehouse_id, SUM(gap_value) lost FROM gold_daily_position "
                "GROUP BY 1",
                reason="fixed",
            ),
            call("submit_answer", answer="W3 lost the most.", sql="SELECT ...", reason="done"),
        ]
    )
    result = ask("Which warehouse lost the most?", runner, chat)
    assert result.status == "finished"
    assert [s.kind for s in result.steps] == ["error", "tool_call", "result"]
    assert "only SELECT" in chat.sent[1]["messages"][-1]["content"]
