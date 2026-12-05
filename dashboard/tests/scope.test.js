// Tests for the warehouse filter's helpers (G1). Run with `npm test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import { weeksForWarehouse, withWarehouse } from "../src/scope.js";

test("an address gets the warehouse added, or stays the same for all warehouses", () => {
  assert.equal(withWarehouse("/summary", null), "/summary");
  assert.equal(withWarehouse("/summary", "W3"), "/summary?warehouse_id=W3");
  assert.equal(withWarehouse("/alerts?limit=5", "W3"), "/alerts?limit=5&warehouse_id=W3");
});

test("the weeks become one warehouse's, and a missing week counts as nothing lost", () => {
  const weeks = [
    {
      week_start: "2025-01-01",
      loss_value: 100,
      loss_units: 5,
      by_warehouse: { W1: 60, W2: 40 },
      units_by_warehouse: { W1: 3, W2: 2 },
    },
    {
      week_start: "2025-01-08",
      loss_value: 30,
      loss_units: 1,
      by_warehouse: { W2: 30 },
      units_by_warehouse: { W2: 1 },
    },
  ];
  assert.equal(weeksForWarehouse(weeks, null), weeks);
  const w1 = weeksForWarehouse(weeks, "W1");
  assert.deepEqual(
    w1.map((w) => [w.week_start, w.loss_value, w.loss_units]),
    [
      ["2025-01-01", 60, 3],
      ["2025-01-08", 0, 0],
    ],
  );
  assert.deepEqual(w1[0].by_warehouse, { W1: 60 });
});
