import assert from "node:assert/strict";
import { test } from "node:test";
import { funnelStages, investigatedAtTop } from "../src/funnel.js";

const risks = [0.69, 0.45, 0.31, 0.25, 0.2, 0.12, 0.05, 0.01].map((risk_score, i) => ({
  warehouse_id: "W1",
  product_id: `P${i}`,
  risk_score,
}));

test("each stage holds the products at its threshold or more, so the funnel only narrows", () => {
  const counts = funnelStages(risks, 1000).map((s) => s.count);
  assert.deepEqual(counts, [8, 6, 5, 3]);
});

test("the first stage is marked capped when the API returned as many scores as asked for", () => {
  assert.equal(funnelStages(risks, 1000)[0].capped, false);
  assert.equal(funnelStages(risks, 8)[0].capped, true);
});

test("no scores give an empty funnel rather than an error", () => {
  assert.deepEqual(
    funnelStages(undefined, 1000).map((s) => s.count),
    [0, 0, 0, 0],
  );
});

test("investigated counts only the top stage's products that have a case", () => {
  const withCase = new Set(["P0", "P3"]); // P3 is below 30%, so it does not count
  assert.equal(
    investigatedAtTop(risks, (r) => withCase.has(r.product_id)),
    1,
  );
});
