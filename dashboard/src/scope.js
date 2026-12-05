// The warehouse filter's pure helpers (G1). Plain JavaScript with no React, so `npm test` can
// check them. The filter's state itself lives in filter.jsx.

// An API address for one warehouse, or unchanged for all of them:
// withWarehouse("/alerts?limit=5", "W3") -> "/alerts?limit=5&warehouse_id=W3".
export function withWarehouse(path, warehouseId) {
  if (!warehouseId) return path;
  const join = path.includes("?") ? "&" : "?";
  return `${path}${join}warehouse_id=${encodeURIComponent(warehouseId)}`;
}

// The weekly history (from GET /trend) as if only one warehouse existed: each week's money and
// units become that warehouse's. A week it has no row for counts as nothing lost.
export function weeksForWarehouse(weeks, warehouseId) {
  if (!warehouseId) return weeks;
  return weeks.map((week) => {
    const value = week.by_warehouse?.[warehouseId] ?? 0;
    const units = week.units_by_warehouse?.[warehouseId] ?? 0;
    return {
      ...week,
      loss_value: value,
      loss_units: units,
      by_warehouse: { [warehouseId]: value },
      units_by_warehouse: { [warehouseId]: units },
    };
  });
}
