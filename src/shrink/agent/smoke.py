"""Check the agent loop against the real Llama on Databricks, with one throwaway tool (T24).

    uv run python -m shrink.agent.smoke             # one small agent run
    uv run python -m shrink.agent.smoke --burst 20  # also: 20 quick calls, to look for limits

The throwaway tool looks up made-up product prices, so the run touches no project data. The
agent has to call it more than once and add the prices up, which shows the loop really goes
round. The burst sends small requests back to back and reports any that were refused, which is
how we learn Free Edition's usage caps (NFR-11).
"""

import argparse
import time

from shrink.agent.client import DatabricksToolChat
from shrink.agent.loop import Limits, Tool, ToolOutput, run_agent, to_json

PRICES = {"P009": 189.99, "P057": 64.50, "P153": 240.00}
EXPECTED_TOTAL = 2 * PRICES["P009"] + 3 * PRICES["P153"]  # 1099.98


def price(product_id: str) -> ToolOutput:
    product_id = product_id.strip().upper()
    if product_id not in PRICES:
        raise ValueError(f"unknown product {product_id}; known: {', '.join(PRICES)}")
    return ToolOutput(f"{product_id} costs ${PRICES[product_id]:.2f}", rows=1)


TOOLS = [
    Tool(
        "get_price",
        "Look up the price of one product.",
        {"product_id": {"type": "string", "description": "A product id such as P009."}},
        required=["product_id"],
        run=price,
    ),
    Tool(
        "submit_answer",
        "Finish with your answer.",
        {"total": {"type": "number", "description": "The total value in dollars."}},
        required=["total"],
        finishing=True,
    ),
]


def smoke_run(chat: DatabricksToolChat) -> bool:
    started = time.monotonic()
    result = run_agent(
        chat,
        instructions="You answer questions about stock value. Use get_price for every price; "
        "never guess one. Then call submit_answer.",
        task="Two units of P009 and three units of P153 went missing. What were they worth?",
        tools=TOOLS,
        limits=Limits(rounds=6, tool_calls=6, model_calls=8, seconds=90),
        agent="smoke",
        on_step=lambda s: print(
            f"  round {s.round}: {s.kind:9} {s.tool_name or '':13} {s.reason or ''}"
            f"{' -> ' + s.result_summary if s.result_summary else ''}"
        ),
    )
    print(to_json(result))
    total = (result.result or {}).get("total")
    passed = result.status == "finished" and total is not None
    passed = passed and abs(float(total) - EXPECTED_TOTAL) < 0.01
    print(
        f"{'PASS' if passed else 'FAIL'}  total {total} (expected {EXPECTED_TOTAL:.2f}), "
        f"{time.monotonic() - started:.1f} s"
    )
    return passed


def burst(chat: DatabricksToolChat, n: int) -> None:
    """Send n tiny requests back to back; count the refused ones."""
    small = DatabricksToolChat(chat.model, chat.client, max_tokens=5)
    refused, times = [], []
    for i in range(n):
        started = time.monotonic()
        try:
            small([{"role": "user", "content": "Say OK."}], [TOOLS[0].schema()], "none")
            times.append(time.monotonic() - started)
        except Exception as error:
            refused.append((i + 1, f"{type(error).__name__}: {str(error)[:120]}"))
    print(f"burst: {n} calls, {len(times)} answered, {len(refused)} refused")
    if times:
        median = sorted(times)[len(times) // 2]
        print(f"  answer time: median {median:.2f} s, max {max(times):.2f} s")
    for number, message in refused[:5]:
        print(f"  call {number} refused: {message}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--burst", type=int, default=0, help="also send this many quick calls")
    args = parser.parse_args(argv)
    chat = DatabricksToolChat()
    passed = smoke_run(chat)
    if args.burst:
        burst(chat, args.burst)
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
