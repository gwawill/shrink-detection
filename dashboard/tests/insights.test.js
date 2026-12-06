// Tests for the overview's insights (F4). Run with `npm test` (Node's built-in test runner).
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  buildInsights,
  nextInsight,
  trendInsight,
  whereInsight,
  whyInsight,
} from "../src/insights.js";

// Eight weeks: W1 steady at 100 a week, W2 from 50 to 150 a week.
const weeks = Array.from({ length: 8 }, (_, i) => {
  const w2 = i < 4 ? 50 : 150;
  return {
    week_start: new Date(Date.UTC(2025, 4, 1 + 7 * i)).toISOString().slice(0, 10),
    loss_units: 1,
    loss_value: 100 + w2,
    by_warehouse: { W1: 100, W2: w2 },
  };
});
const text = (insight) => insight.parts.map((p) => (typeof p === "string" ? p : p.strong)).join("");

test("the trend compares the last four weeks with the four before", () => {
  const insight = trendInsight(weeks);
  // 4 x 250 = 1,000 against 4 x 150 = 600: up 67%.
  assert.equal(insight.tone, "bad");
  assert.equal(
    text(insight),
    "Loss is up 67% over the last 4 weeks: $1,000, against $600 the 4 weeks before.",
  );
  assert.match(insight.basis, /29 May–19 Jun against 1 May–22 May/);
});

test("a change under 5% is steady, and too few weeks give no trend", () => {
  const flat = weeks.map((w) => ({ ...w, loss_value: 100 }));
  assert.equal(trendInsight(flat).tone, "neutral");
  assert.match(text(trendInsight(flat)), /steady/);
  assert.equal(trendInsight(weeks.slice(0, 7)), null);
});

test("where names the warehouse that moved the total", () => {
  const insight = whereInsight(weeks, (id) => ({ W2: "Reno" })[id]);
  assert.equal(insight.driver, "W2");
  // W2: 600 against 200, now 600 of 1,000.
  assert.equal(
    text(insight),
    "Reno drove most of the rise: +$400 ($600 against $200), now 60% of all loss.",
  );
});

test("when loss falls, where names the biggest fall", () => {
  const falling = [...weeks].reverse().map((w, i) => ({ ...w, week_start: weeks[i].week_start }));
  const insight = whereInsight(falling);
  assert.equal(insight.tone, "good");
  assert.match(text(insight), /^W2 drove most of the fall: −\$400/);
});

test("why picks the biggest cause of the loss counted at that warehouse", () => {
  const findings = [
    { level: "warehouse", pattern: "many_small_losses", warehouse_id: "W2", value: 300 },
    { level: "dock", pattern: "one_dock", warehouse_id: "W2", value: 100 },
    { level: "dock", pattern: "one_dock", warehouse_id: "W1", value: 900 },
    // Product rows a pattern explains are already inside that pattern: not counted twice.
    { level: "product", pattern: "one_dock", warehouse_id: "W2", value: 5000 },
  ];
  const insight = whyInsight(findings, "W2", () => "Reno");
  assert.equal(
    text(insight),
    "At Reno, the pattern behind most loss is many small losses at one warehouse: $300, 75% of its counted loss.",
  );
  assert.equal(insight.href, "#patterns");
});

test("when most counted loss is unexplained, why says so (G3b)", () => {
  const findings = [
    { level: "product", pattern: "unexplained", warehouse_id: "W4", value: 600 },
    { level: "product", pattern: "unexplained", warehouse_id: "W4", value: 300 },
    { level: "employee", pattern: "employee_writeoffs", warehouse_id: "W4", value: 100 },
  ];
  const insight = whyInsight(findings, "W4", () => "Allentown");
  assert.equal(
    text(insight),
    "At Allentown, most loss has no detected pattern yet: $900 in unexplained shortfalls, 90% of its counted loss.",
  );
  assert.equal(insight.href, "#losses");
});

test("a transfer route is road loss: a separate sentence at either end, never the cause", () => {
  const route = {
    level: "route",
    pattern: "transfer_mismatch",
    warehouse_id: "W1",
    to_warehouse_id: "W4",
    value: 13431,
  };
  const findings = [
    route,
    { level: "product", pattern: "unexplained", warehouse_id: "W4", value: 23206 },
  ];
  const name = (id) => ({ W1: "Memphis", W4: "Allentown" })[id];
  const allentown = whyInsight(findings, "W4", name);
  assert.equal(
    text(allentown),
    "At Allentown, most loss has no detected pattern yet: $23,206 in unexplained shortfalls. " +
      "Separately, transfers from Memphis lost $13,431 on the road.",
  );
  assert.match(allentown.basis, /Road losses are not in its counts/);
  assert.equal(
    text(whyInsight(findings, "W1", name)),
    "No loss has been found in Memphis's stock counts yet. " +
      "Separately, transfers to Allentown lost $13,431 on the road.",
  );
});

test("with nothing at the warehouse there is no why; without one, the biggest overall", () => {
  const findings = [{ level: "dock", pattern: "one_dock", warehouse_id: "W5", value: 900 }];
  assert.equal(
    whyInsight(findings, "W3", () => "Reno"),
    null,
  );
  assert.match(text(whyInsight(findings, null)), /^The biggest pattern is short deliveries/);
});

test("next step counts the risks nobody investigated and names the riskiest", () => {
  const risks = [
    { product_id: "P1", warehouse_id: "W1", risk_rank: 1, risk_score: 0.69 },
    { product_id: "P2", warehouse_id: "W2", risk_rank: 2, risk_score: 0.57 },
    { product_id: "P3", warehouse_id: "W2", risk_rank: 3, risk_score: 0.49 },
  ];
  const insight = nextInsight(risks, (r) => r.product_id === "P1", {
    product: (id) => `Shoe ${id}`,
    warehouse: () => "Allentown",
  });
  assert.equal(
    text(insight),
    "2 of the top 3 risks have no investigation yet. Start with Shoe P2 at Allentown (57% risk).",
  );
  assert.equal(nextInsight(risks, () => true).tone, "good");
});

test("buildInsights leaves out what the data cannot support yet", () => {
  assert.deepEqual(buildInsights({ weeks: [], findings: [], risks: [] }), []);
  const keys = buildInsights({ weeks, findings: [], risks: [] }).map((i) => i.key);
  assert.deepEqual(keys, ["trend", "where"]);
});

test("filtered to one warehouse, the trend names it and Where is left out (G1)", () => {
  const day = (i) => new Date(Date.UTC(2025, 0, 1 + 7 * i)).toISOString().slice(0, 10);
  const weeks = Array.from({ length: 8 }, (_, i) => ({
    week_start: day(i),
    loss_value: i < 4 ? 100 : 150,
    by_warehouse: { W1: i < 4 ? 100 : 150 },
  }));
  const insights = buildInsights({
    weeks,
    findings: [],
    risks: [],
    names: { warehouse: (id) => ({ W1: "Reno" })[id] },
    warehouse: "W1",
  });
  assert.deepEqual(
    insights.map((i) => i.key),
    ["trend"],
  );
  assert.equal(insights[0].parts[0], "Loss at Reno is up ");
});
