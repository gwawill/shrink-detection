// The overview's insights (F4): a few plain sentences on what changed and why, each built from
// numbers the dashboard already has, with the basis it was computed from and a link to the
// detail. No AI writes them: every figure is exact and they appear as soon as the data does.
//
// Plain JavaScript with no React, so `npm test` (Node's built-in test runner) can check them.
//
// Each insight is { key, label, tone, parts, basis, href }:
//   tone   "bad" | "good" | "neutral", shown as a small mark next to the label
//   parts  the sentence, as strings and { strong: "..." } for the numbers to emphasise
//   basis  one short line saying what the sentence was computed from
import { formatMoney, formatPercent, patternLabel } from "./format.js";

const STEADY = 0.05; // a change under 5% is "steady"

const sum = (list, pick) => list.reduce((total, item) => total + pick(item), 0);

// "28 May" from "2025-05-28" (dates are plain days, read as UTC).
const shortDay = (day) =>
  new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" }).format(
    new Date(`${day}T00:00:00Z`),
  );

// The last `period` weeks and the `period` before them, or null if there are not enough weeks.
export function periods(weeks, period = 4) {
  if (weeks.length < 2 * period) return null;
  return { last: weeks.slice(-period), previous: weeks.slice(-2 * period, -period) };
}

const span = (list) =>
  `${shortDay(list[0].week_start)}–${shortDay(list[list.length - 1].week_start)}`;

// 1. Trend: is loss rising or falling? With a place (G1: the warehouse filter), at that place.
export function trendInsight(weeks, period = 4, place = null) {
  const p = periods(weeks, period);
  if (!p) return null;
  const last = sum(p.last, (w) => w.loss_value);
  const previous = sum(p.previous, (w) => w.loss_value);
  if (previous <= 0) return null;
  const change = (last - previous) / previous;
  const steady = Math.abs(change) < STEADY;
  const direction = change > 0 ? "up" : "down";
  const loss = place ? `Loss at ${place}` : "Loss";
  return {
    key: "trend",
    label: "Trend",
    tone: steady ? "neutral" : change > 0 ? "bad" : "good",
    parts: steady
      ? [`${loss} is steady over the last ${period} weeks at `, { strong: formatMoney(last) }, "."]
      : [
          `${loss} is ${direction} `,
          { strong: formatPercent(Math.abs(change)) },
          ` over the last ${period} weeks: `,
          { strong: formatMoney(last) },
          `, against ${formatMoney(previous)} the ${period} weeks before.`,
        ],
    basis: `Money missing at stock counts, weeks of ${span(p.last)} against ${span(p.previous)}.`,
    href: "#overview",
  };
}

// Each warehouse's loss in the two periods: [{ id, last, previous, delta }].
export function warehouseChanges(weeks, period = 4) {
  const p = periods(weeks, period);
  if (!p) return [];
  const ids = [...new Set(weeks.flatMap((w) => Object.keys(w.by_warehouse ?? {})))];
  return ids.map((id) => {
    const last = sum(p.last, (w) => w.by_warehouse?.[id] ?? 0);
    const previous = sum(p.previous, (w) => w.by_warehouse?.[id] ?? 0);
    return { id, last, previous, delta: last - previous };
  });
}

// 2. Where: the warehouse that moved the total most in its direction.
export function whereInsight(weeks, warehouseName = (id) => id, period = 4) {
  const changes = warehouseChanges(weeks, period);
  if (!changes.length) return null;
  const total = sum(changes, (c) => c.delta);
  const rising = total >= 0;
  const driver = [...changes].sort((a, b) => (rising ? b.delta - a.delta : a.delta - b.delta))[0];
  if (!driver || driver.delta === 0 || (rising ? driver.delta < 0 : driver.delta > 0)) return null;
  const lastTotal = sum(changes, (c) => c.last);
  const name = warehouseName(driver.id) ?? driver.id;
  return {
    key: "where",
    label: "Where",
    tone: rising ? "bad" : "good",
    driver: driver.id,
    parts: [
      { strong: name },
      rising ? " drove most of the rise: " : " drove most of the fall: ",
      { strong: `${rising ? "+" : "−"}${formatMoney(Math.abs(driver.delta))}` },
      ` (${formatMoney(driver.last)} against ${formatMoney(driver.previous)})`,
      lastTotal > 0 ? `, now ${formatPercent(driver.last / lastTotal)} of all loss.` : ".",
    ],
    basis: `Each warehouse's last ${period} weeks against its ${period} weeks before.`,
    href: "#map",
  };
}

// 3. Why: what explains the loss counted at that warehouse (G3b).
//
// A warehouse's counted loss is what its own stock counts found missing: its patterns found
// inside it (a dock, an employee, many small losses) and its product shortfalls no pattern
// explains. A transfer route is different: transfers record the units that arrived, so stock
// lost on the road never appears in either warehouse's counts. Routes touching the warehouse
// are therefore added as a separate sentence, never offered as the cause of its counted loss.
// Without a warehouse, the sentence names the biggest pattern overall.
const UNEXPLAINED = new Set(["unexplained", "discovered"]);

function countedAt(findings, warehouseId) {
  const totals = new Map();
  for (const f of findings) {
    if (f.warehouse_id !== warehouseId || !(f.value > 0)) continue;
    const counts =
      f.level === "product" ? UNEXPLAINED.has(f.pattern) : !["route", "rule"].includes(f.level);
    if (counts) totals.set(f.pattern, (totals.get(f.pattern) ?? 0) + f.value);
  }
  return [...totals.entries()]
    .map(([pattern, value]) => ({ pattern, value }))
    .sort((a, b) => b.value - a.value);
}

export function whyInsight(findings, warehouseId, warehouseName = (id) => id) {
  const all = findings ?? [];
  const name = (id) => warehouseName(id) ?? id;

  if (!warehouseId) {
    const patterns = all.filter((f) => f.level !== "product" && f.value > 0);
    if (!patterns.length) return null;
    const top = [...patterns].sort((a, b) => b.value - a.value)[0];
    return {
      key: "why",
      label: "Why",
      tone: "neutral",
      href: "#patterns",
      parts: [
        "The biggest pattern is ",
        { strong: patternLabel(top.pattern).toLowerCase() },
        ": ",
        { strong: formatMoney(top.value) },
        ".",
      ],
      basis: "Detection's pattern findings, all time.",
    };
  }

  const place = name(warehouseId);
  const counted = countedAt(all, warehouseId);
  const total = sum(counted, (c) => c.value);
  const road = all
    .filter(
      (f) =>
        f.level === "route" &&
        f.value > 0 &&
        (f.warehouse_id === warehouseId || f.to_warehouse_id === warehouseId),
    )
    .sort((a, b) => b.value - a.value)[0];
  if (!counted.length && !road) return null;

  const parts = [];
  const top = counted[0];
  const share =
    counted.length > 1 ? `, ${formatPercent(top.value / total)} of its counted loss.` : ".";
  if (!top) {
    parts.push(`No loss has been found in ${place}'s stock counts yet.`);
  } else if (UNEXPLAINED.has(top.pattern)) {
    parts.push(
      `At ${place}, most loss has no detected pattern yet: `,
      { strong: formatMoney(top.value) },
      ` in ${top.pattern === "discovered" ? "shortfalls a new rule caught" : "unexplained shortfalls"}${share}`,
    );
  } else {
    parts.push(
      `At ${place}, the pattern behind most loss is `,
      { strong: patternLabel(top.pattern).toLowerCase() },
      ": ",
      { strong: formatMoney(top.value) },
      share,
    );
  }
  if (road) {
    const arriving = road.to_warehouse_id === warehouseId;
    parts.push(
      ` Separately, transfers ${arriving ? "from" : "to"} ${name(arriving ? road.warehouse_id : road.to_warehouse_id)} lost `,
      { strong: formatMoney(road.value) },
      " on the road.",
    );
  }
  return {
    key: "why",
    label: "Why",
    tone: "neutral",
    href: top && UNEXPLAINED.has(top.pattern) ? "#losses" : "#patterns",
    parts,
    basis: road
      ? `Detection's findings at ${place}, all time. Road losses are not in its counts.`
      : `Detection's findings at ${place}, all time.`,
  };
}

// 4. Next step: the top risks nobody has investigated, and the riskiest of them.
export function nextInsight(risks, investigated, names = {}) {
  const list = risks ?? [];
  if (!list.length) return null;
  const open = list.filter((r) => !investigated(r));
  const product = names.product ?? ((id) => id);
  const warehouse = names.warehouse ?? ((id) => id);
  if (!open.length) {
    return {
      key: "next",
      label: "Next step",
      tone: "good",
      parts: [`All top ${list.length} risks have been investigated.`],
      basis: "The risk model's top products and the agents' case files.",
      href: "#risks",
    };
  }
  const first = [...open].sort((a, b) => a.risk_rank - b.risk_rank)[0];
  return {
    key: "next",
    label: "Next step",
    tone: "bad",
    parts: [
      { strong: `${open.length} of the top ${list.length}` },
      " risks have no investigation yet. Start with ",
      { strong: product(first.product_id) ?? first.product_id },
      ` at ${warehouse(first.warehouse_id) ?? first.warehouse_id} (${formatPercent(first.risk_score)} risk).`,
    ],
    basis: "The risk model's top products and the agents' case files.",
    href: "#risks",
  };
}

// All four, in reading order, leaving out any the data cannot support yet. With a warehouse
// (G1: the overview is filtered to one), `weeks` and `risks` are already that warehouse's, and
// "Where" is left out because the place is already chosen.
export function buildInsights({
  weeks,
  findings,
  risks,
  investigated,
  names = {},
  period = 4,
  warehouse = null,
}) {
  const warehouseName = names.warehouseShort ?? names.warehouse ?? ((id) => id);
  const place = warehouse ? (warehouseName(warehouse) ?? warehouse) : null;
  const where = warehouse ? null : whereInsight(weeks ?? [], warehouseName, period);
  return [
    trendInsight(weeks ?? [], period, place),
    where,
    whyInsight(findings, warehouse ?? where?.driver, warehouseName),
    nextInsight(risks, investigated ?? (() => false), names),
  ].filter(Boolean);
}
