// Losses over time (F2): the overview's big chart, plus two small pieces the cards use.
//
// - Sparkline: a tiny line of the rolling four-week total, with no axes, just the shape.
// - Delta: "▲ 23%" against the previous four weeks. More loss is bad, so up is in the warning
//   colour and down in green, and the arrow says the same, so colour is never the only clue.
// - LossOverTime: one bar per week (the money its counts found missing) and a line for the
//   four-week average, on one money axis. Hover or focus a week for its numbers; "Table"
//   lists every week without hovering. The range buttons choose how many weeks to show.
import { useEffect, useRef, useState } from "react";
import { formatMoney, formatMoneyShort, formatNumber, formatPercent } from "../format";
import { useFilter } from "../filter";
import { useNames } from "../names";
import { monthLabel, niceTicks, PERIOD_WEEKS, useTrend, weekLabel, weekLabelYear } from "../trend";
import Panel from "./Panel";

// ---- Sparkline ----------------------------------------------------------------------------

// The values as a line with a soft fill underneath, stretched to the box it sits in. The SVG
// stretches (preserveAspectRatio "none") but its line keeps 2 px ("non-scaling-stroke"); the
// end dot is plain HTML, so it stays round.
export function Sparkline({ values, label }) {
  const points = values.filter((v) => v != null);
  if (points.length < 2) return null;
  const max = Math.max(...points);
  const min = Math.min(...points);
  const span = max - min || 1;
  const x = (i) => (i / (points.length - 1)) * 100;
  const y = (v) => 4 + (1 - (v - min) / span) * 32; // 4..36 in a 40-high box
  const line = points.map((v, i) => `${i ? "L" : "M"}${x(i)},${y(v)}`).join(" ");
  const last = points[points.length - 1];
  return (
    <span className="sparkline" role="img" aria-label={label}>
      <svg viewBox="0 0 100 40" preserveAspectRatio="none" aria-hidden="true">
        <path className="sparkline-area" d={`${line} L100,40 L0,40 Z`} />
        <path className="sparkline-line" d={line} vectorEffect="non-scaling-stroke" />
      </svg>
      <span
        className="sparkline-dot"
        style={{ left: "100%", top: `${(y(last) / 40) * 100}%` }}
        aria-hidden="true"
      />
    </span>
  );
}

// ---- Delta --------------------------------------------------------------------------------

export function Delta({ change }) {
  if (change == null) return null;
  const flat = Math.abs(change) < 0.005;
  const kind = flat ? "flat" : change > 0 ? "bad" : "good";
  const arrow = flat ? "→" : change > 0 ? "▲" : "▼";
  return (
    <span className={`delta delta-${kind}`}>
      <span aria-hidden="true">{arrow}</span>
      {flat ? "no change" : formatPercent(Math.abs(change))}
      <span className="sr-only">{change > 0 ? " more" : " less"}</span>
    </span>
  );
}

// ---- Loss over time -----------------------------------------------------------------------

const RANGES = [
  { weeks: 8, label: "8W" },
  { weeks: 12, label: "12W" },
  { weeks: null, label: "All" },
];
const HEIGHT = 300; // H3: taller, to stand level with the donut beside it
const PAD = { top: 12, right: 12, bottom: 28, left: 52 };

export default function LossOverTime({ className }) {
  const { warehouse: chosen } = useFilter(); // G1: one warehouse's weeks, or everyone's
  const { weeks, loading, error } = useTrend(chosen);
  const [range, setRange] = useState(null); // null = all weeks
  const [view, setView] = useState("chart");
  const shown = range ? weeks.slice(-range) : weeks;
  const last = weeks[weeks.length - 1];

  return (
    <Panel
      className={className}
      title="Loss over time"
      subtitle={last ? `Weekly, to ${weekLabelYear(last.week_start)}` : undefined}
      loading={loading && !weeks.length}
      shape="chart"
      error={error}
      action={
        <div className="panel-actions">
          <Segmented
            label="Range"
            options={RANGES.map((r) => ({ value: r.weeks, label: r.label }))}
            value={range}
            onChange={setRange}
          />
          <Segmented
            label="Show as"
            options={[
              { value: "chart", label: "Chart" },
              { value: "table", label: "Table" },
            ]}
            value={view}
            onChange={setView}
          />
        </div>
      }
    >
      {weeks.length === 0 ? (
        <p className="muted">
          No weekly history yet. It appears after the next publish from Databricks.
        </p>
      ) : view === "chart" ? (
        <WeekChart weeks={shown} filtered={Boolean(chosen)} />
      ) : (
        <WeekTable weeks={shown} />
      )}
    </Panel>
  );
}

function Segmented({ label, options, value, onChange }) {
  return (
    <div className="segmented" role="group" aria-label={label}>
      {options.map((option) => (
        <button
          key={option.label}
          type="button"
          className={value === option.value ? "is-active" : ""}
          aria-pressed={value === option.value}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

// The chart is drawn at the panel's real width (measured with a ResizeObserver, a browser
// feature that reports size changes), so text and lines are never stretched.
function useWidth() {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);
  return [box, width];
}

function WeekChart({ weeks, filtered }) {
  const [box, width] = useWidth();
  const [active, setActive] = useState(null); // the hovered or focused week's index
  const { warehouse } = useNames();

  const plotW = Math.max(0, width - PAD.left - PAD.right);
  const plotH = HEIGHT - PAD.top - PAD.bottom;
  const ticks = niceTicks(Math.max(...weeks.map((w) => w.loss_value)));
  const top = ticks[ticks.length - 1];
  const step = weeks.length ? plotW / weeks.length : 0;
  const barW = Math.max(2, Math.min(24, step - 2)); // at most 24 px, at least a 2 px gap
  const x = (i) => PAD.left + step * i + step / 2;
  const y = (v) => PAD.top + plotH * (1 - v / top);
  const latest = weeks.length - PERIOD_WEEKS; // the last four weeks are drawn darker

  // The average line, only where it exists (from the fourth week of all the history on).
  const line = weeks
    .map((w, i) => (w.average == null ? null : [x(i), y(w.average)]))
    .reduce((path, point) => {
      if (!point) return path;
      return `${path}${path ? "L" : "M"}${point[0]},${point[1]}`;
    }, "");

  // A month label under the first week of each month.
  const months = weeks
    .map((w, i) => ({ i, month: monthLabel(w.week_start) }))
    .filter((m, i, all) => i === 0 || m.month !== all[i - 1].month);

  const hovered = active == null ? null : weeks[active];
  // The tooltip sits beside the crosshair, never over the bar: on its right, or on its left
  // when the week is in the right half of the chart.
  const tipOnLeft = hovered && x(active) > width / 2;

  return (
    <div className="trend-chart" ref={box} onPointerLeave={() => setActive(null)}>
      <ul className="chart-legend trend-legend" aria-label="Legend">
        <li className="legend-bar">Weekly loss</li>
        <li className="legend-bar legend-bar-strong">Last {PERIOD_WEEKS} weeks</li>
        <li className="legend-line">{PERIOD_WEEKS}-week average</li>
      </ul>
      {width > 0 && (
        <svg width={width} height={HEIGHT} role="img" aria-label="Money lost per week">
          {/* H3: the bars' fill in the glass look, blue at the top fading to violet. The
              stops take their colours from styles.css, and light mode does not use it. */}
          <defs>
            <linearGradient id="trend-fill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0" className="trend-stop-top" />
              <stop offset="1" className="trend-stop-bottom" />
            </linearGradient>
          </defs>
          {ticks.map((t) => (
            <g key={t}>
              <line
                className="trend-grid"
                x1={PAD.left}
                x2={width - PAD.right}
                y1={y(t)}
                y2={y(t)}
              />
              <text className="trend-axis" x={PAD.left - 8} y={y(t)} dy="0.32em" textAnchor="end">
                {formatMoneyShort(t)}
              </text>
            </g>
          ))}
          {months.map((m) => (
            <text
              key={m.i}
              className="trend-axis"
              x={x(m.i)}
              y={HEIGHT - 8}
              textAnchor={m.i === 0 ? "start" : "middle"}
            >
              {m.month}
            </text>
          ))}
          {hovered && (
            <line
              className="trend-crosshair"
              x1={x(active)}
              x2={x(active)}
              y1={PAD.top}
              y2={PAD.top + plotH}
            />
          )}
          {weeks.map((w, i) => {
            const h = Math.max(0, y(0) - y(w.loss_value));
            return (
              <path
                key={w.week_start}
                className={`trend-bar${i >= latest ? " is-latest" : ""}${
                  active != null && active !== i ? " is-dim" : ""
                }`}
                d={roundedTop(x(i) - barW / 2, y(0) - h, barW, h, Math.min(4, barW / 2))}
              />
            );
          })}
          {line && <path className="trend-line" d={line} />}
          {hovered?.average != null && (
            <circle className="trend-point" cx={x(active)} cy={y(hovered.average)} r="4" />
          )}
          {/* Hit areas: one full-height strip per week, wider than its bar, so the pointer
              or the keyboard (Tab steps week by week) can pick a week easily. */}
          {weeks.map((w, i) => (
            <rect
              key={w.week_start}
              className="trend-hit"
              x={PAD.left + step * i}
              y={PAD.top}
              width={step}
              height={plotH}
              tabIndex={0}
              aria-label={`Week of ${weekLabel(w.week_start)}: ${formatMoney(w.loss_value)}`}
              onPointerEnter={() => setActive(i)}
              onFocus={() => setActive(i)}
              onBlur={() => setActive(null)}
            />
          ))}
        </svg>
      )}
      {hovered && (
        <div
          className={`chart-tip trend-tip${tipOnLeft ? " is-left" : ""}`}
          style={{ left: x(active) + (tipOnLeft ? -14 : 14) }}
          role="status"
        >
          <span className="chart-tip-label">Week of {weekLabelYear(hovered.week_start)}</span>
          <strong className="chart-tip-value">{formatMoney(hovered.loss_value)}</strong>
          <span className="chart-tip-sub">{formatNumber(hovered.loss_units)} units missing</span>
          {hovered.average != null && (
            <span className="chart-tip-sub">
              {PERIOD_WEEKS}-week average {formatMoney(hovered.average)}
            </span>
          )}
          {/* With one warehouse chosen, "Most at ..." would only repeat its name. */}
          {!filtered && <TopWarehouse week={hovered} warehouse={warehouse} />}
        </div>
      )}
    </div>
  );
}

// The warehouse that lost the most that week, if any.
function TopWarehouse({ week, warehouse }) {
  const [id, value] = Object.entries(week.by_warehouse).sort((a, b) => b[1] - a[1])[0] ?? [];
  if (!id || !value) return null;
  return (
    <span className="chart-tip-sub">
      Most at {warehouse(id) ?? id} ({formatPercent(value / week.loss_value)})
    </span>
  );
}

// A bar whose top corners are rounded (the end that carries the value) and whose base is
// square on the axis.
function roundedTop(x, y, w, h, r) {
  if (h <= 0) return "";
  const radius = Math.min(r, h);
  return (
    `M${x},${y + h} V${y + radius} Q${x},${y} ${x + radius},${y} ` +
    `H${x + w - radius} Q${x + w},${y} ${x + w},${y + radius} V${y + h} Z`
  );
}

function WeekTable({ weeks }) {
  return (
    <div className="table-scroll trend-table">
      <table className="data-table">
        <thead>
          <tr>
            <th>Week of</th>
            <th className="right">Units missing</th>
            <th className="right">Money lost</th>
            <th className="right">{PERIOD_WEEKS}-week average</th>
          </tr>
        </thead>
        <tbody>
          {[...weeks].reverse().map((w) => (
            <tr key={w.week_start}>
              <td>{weekLabelYear(w.week_start)}</td>
              <td className="right num">{formatNumber(w.loss_units)}</td>
              <td className="right num strong">{formatMoney(w.loss_value)}</td>
              <td className="right num">{w.average == null ? "–" : formatMoney(w.average)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
