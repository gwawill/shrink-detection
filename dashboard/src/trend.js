// Losses over time (F2), from GET /trend: one entry per week, oldest first.
//
// Stock is counted in waves: most weeks a few products, and every four to five weeks almost
// everything. So single weeks jump up and down, and the honest way to see a trend is a rolling
// total: for each week, the money lost in it and the three weeks before. The cards compare the
// last four weeks with the four before them for the same reason.
import { useMemo } from "react";
import { useApi } from "./api";
import { weeksForWarehouse } from "./scope.js";

export const PERIOD_WEEKS = 4;
const REFRESH_MS = 60000;

// The weeks, each with `rolling` (the last four weeks' total, from the fourth week on) and
// `average` (that total divided by four, a week's typical loss).
export function withRolling(weeks) {
  return weeks.map((week, index) => {
    if (index < PERIOD_WEEKS - 1) return { ...week, rolling: null, average: null };
    const window = weeks.slice(index - PERIOD_WEEKS + 1, index + 1);
    const rolling = window.reduce((sum, w) => sum + w.loss_value, 0);
    return { ...week, rolling, average: rolling / PERIOD_WEEKS };
  });
}

// The last four weeks against the four before: { last, previous, change }, where change is a
// fraction (0.23 = 23% more) or null when there is nothing to compare with.
export function periodChange(weeks) {
  const total = (list) => list.reduce((sum, w) => sum + w.loss_value, 0);
  const last = weeks.slice(-PERIOD_WEEKS);
  const previous = weeks.slice(-2 * PERIOD_WEEKS, -PERIOD_WEEKS);
  const lastTotal = total(last);
  const previousTotal = total(previous);
  return {
    last: lastTotal,
    previous: previousTotal,
    change:
      previous.length === PERIOD_WEEKS && previousTotal > 0
        ? (lastTotal - previousTotal) / previousTotal
        : null,
  };
}

// The trend, ready to draw: { weeks (with rolling totals), period, loading, error }. Given a
// warehouse (G1), every number is that warehouse's alone.
export function useTrend(warehouseId = null) {
  const { data, error, loading } = useApi("/trend", REFRESH_MS);
  return useMemo(() => {
    const weeks = withRolling(weeksForWarehouse(data?.weeks ?? [], warehouseId));
    return { weeks, period: periodChange(weeks), loading, error };
  }, [data, error, loading, warehouseId]);
}

// Round numbers for a chart's value axis: [0, step, 2 step, ...] reaching at least `max`.
export function niceTicks(max, count = 4) {
  if (!(max > 0)) return [0, 1];
  const rough = max / count;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= rough);
  const ticks = [];
  for (let value = 0; value < max + step; value += step) ticks.push(value);
  return ticks;
}

// "2025-06-18" -> "18 Jun". Dates from the API are plain days, so they are read as UTC.
const DAY = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  timeZone: "UTC",
});
const DAY_YEAR = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});
const MONTH = new Intl.DateTimeFormat("en-GB", {
  month: "short",
  timeZone: "UTC",
});

export const weekLabel = (day) => DAY.format(new Date(`${day}T00:00:00Z`));
export const weekLabelYear = (day) => DAY_YEAR.format(new Date(`${day}T00:00:00Z`));
export const monthLabel = (day) => MONTH.format(new Date(`${day}T00:00:00Z`));
