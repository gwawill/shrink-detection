// The overview page (E2): the headline numbers, then a grid that answers "where should I look
// first?" on one screen. Each panel is a short preview with a link to its full page.
//
// Since G1 a filter bar on top narrows the whole page to one warehouse. Every panel reads the
// choice from useFilter(); "Loss by warehouse" keeps all its bars, to compare against, and
// fades the others.
//
//   Insights (F4: what changed, where, why, and the next step, full width)
//   Loss over time (F2: weekly bars and a four-week average, full width)
//   Loss by warehouse (a chart)      | Live alerts (the newest few)
//   Top risks, next 30 days          | Latest agent cases
import { useContext, useMemo, useRef, useState } from "react";
import { useApi } from "../api";
import { CaseContext } from "../cases";
import { useFilter } from "../filter";
import {
  cityName,
  formatAgo,
  formatMoney,
  formatMoneyShort,
  formatPercent,
  lossByPattern,
  PATTERN_ORDER,
  patternLabel,
  patternShort,
} from "../format";
import { useNames, useNameText } from "../names";
import { withWarehouse } from "../scope.js";
import { whatHappened } from "./AlertsTable";
import Panel, { PanelLink } from "./Panel";
import { ConfidencePill, PatternChip } from "./RunDetail";
import Insights from "./Insights";
import SummaryCards from "./SummaryCards";
import LossOverTime from "./TrendChart";

const PREVIEW_ROWS = 6;
const FEED_ROWS = 5;

export default function Overview() {
  return (
    <>
      <FilterBar />
      <SummaryCards />
      <div className="overview-grid">
        <Insights className="span-12" />
        <LossOverTime className="span-12" />
        <LossChart />
        <AlertsFeed />
        <TopRisks />
        <LatestCases />
      </div>
    </>
  );
}

// ---- Filter bar (G1) ---------------------------------------------------------------------

// "Warehouse: All warehouses" above the cards. A plain <select> (the browser's own drop-down),
// because it already works with the keyboard, screen readers and phones.
function FilterBar() {
  const { warehouse: chosen, setWarehouse } = useFilter();
  const { warehouse, warehouseIds } = useNames();
  const city = (id) => cityName(warehouse(id)) ?? id;
  const options = [...warehouseIds].sort((a, b) => city(a).localeCompare(city(b)));
  return (
    <div className="filter-bar" role="group" aria-label="Filters">
      <label className={`filter${chosen ? " is-set" : ""}`}>
        <span className="filter-label">Warehouse</span>
        <select value={chosen ?? ""} onChange={(event) => setWarehouse(event.target.value)}>
          <option value="">All warehouses</option>
          {/* A remembered choice shows even before the names arrive. */}
          {chosen && !options.includes(chosen) && <option value={chosen}>{chosen}</option>}
          {options.map((id) => (
            <option key={id} value={id}>
              {city(id)}
            </option>
          ))}
        </select>
      </label>
      {chosen && (
        <button type="button" className="filter-clear" onClick={() => setWarehouse(null)}>
          Clear filter
        </button>
      )}
    </div>
  );
}

// ---- Loss by warehouse -------------------------------------------------------------------

// One horizontal bar per warehouse, its length the money lost, split into the patterns that
// explain it. Counted like the map and the headline (lossByPattern). Hover or focus a part
// for its amount; "Table" shows every number without hovering.
function LossChart() {
  const { data: map, error: mapError } = useApi("/map", 30000);
  const { data: findings, error, loading } = useApi("/findings?limit=1000");
  const [view, setView] = useState("chart");
  const { warehouse: chosen } = useFilter();

  const rows = useMemo(() => {
    const list = (map?.warehouses ?? []).map((w) => {
      const parts = lossByPattern(
        (findings ?? []).filter((f) => f.warehouse_id === w.warehouse_id),
      );
      return {
        id: w.warehouse_id,
        name: w.name ?? w.warehouse_id,
        city: w.city ?? cityName(w.name) ?? w.warehouse_id,
        parts,
        total: parts.reduce((sum, p) => sum + p.value, 0),
      };
    });
    return list.sort((a, b) => b.total - a.total);
  }, [map, findings]);
  const present = PATTERN_ORDER.filter((p) =>
    rows.some((r) => r.parts.some((x) => x.pattern === p)),
  );

  return (
    <Panel
      className="span-8"
      title="Loss by warehouse"
      loading={loading || !map}
      shape="hbars"
      error={error ?? mapError}
      action={
        <div className="segmented" role="group" aria-label="Show as">
          {["chart", "table"].map((option) => (
            <button
              key={option}
              type="button"
              className={view === option ? "is-active" : ""}
              aria-pressed={view === option}
              onClick={() => setView(option)}
            >
              {option === "chart" ? "Chart" : "Table"}
            </button>
          ))}
        </div>
      }
    >
      {view === "chart" ? (
        <StackedBars rows={rows} present={present} chosen={chosen} />
      ) : (
        <LossTable rows={rows} present={present} />
      )}
    </Panel>
  );
}

function StackedBars({ rows, present, chosen }) {
  const frame = useRef(null);
  const [tip, setTip] = useState(null); // { x, y, value, label, share } while a part is hovered
  const biggest = Math.max(0, ...rows.map((r) => r.total));
  if (biggest === 0) return <p className="muted">No losses found yet.</p>;

  // Place the tooltip next to the pointer, or above the part when it has keyboard focus.
  function show(event, row, part) {
    const box = frame.current.getBoundingClientRect();
    const mark = event.currentTarget.getBoundingClientRect();
    const x = event.clientX ? event.clientX - box.left : mark.left + mark.width / 2 - box.left;
    const y = (event.clientY ? event.clientY : mark.top) - box.top;
    setTip({
      x,
      y,
      value: formatMoney(part.value),
      label: `${patternLabel(part.pattern)} · ${row.city}`,
      share: `${formatPercent(part.value / row.total)} of ${row.city}'s loss`,
    });
  }

  return (
    <div className="loss-chart" ref={frame} onPointerLeave={() => setTip(null)}>
      <ul className="chart-legend" aria-label="Patterns">
        {present.map((pattern) => (
          <li key={pattern} data-pattern={pattern}>
            {patternShort(pattern)}
          </li>
        ))}
      </ul>
      <ul className="hbars">
        {rows.map((row) => (
          <li key={row.id} className={`hbar-row${chosen && row.id !== chosen ? " is-dim" : ""}`}>
            <span className="hbar-label" title={row.name}>
              {row.city}
            </span>
            <span className="hbar-track">
              <span
                className="hbar"
                style={{ width: `${(row.total / biggest) * 100}%` }}
                role="img"
                aria-label={`${row.name}: ${formatMoney(row.total)} lost`}
              >
                {row.parts.map((part) => (
                  <span
                    key={part.pattern}
                    className="hbar-seg"
                    data-pattern={part.pattern}
                    style={{ flexGrow: part.value }}
                    tabIndex={0}
                    aria-label={`${patternLabel(part.pattern)}: ${formatMoney(part.value)}`}
                    onPointerMove={(event) => show(event, row, part)}
                    onFocus={(event) => show(event, row, part)}
                    onBlur={() => setTip(null)}
                  />
                ))}
              </span>
            </span>
            <span className="hbar-value">{formatMoneyShort(row.total)}</span>
          </li>
        ))}
      </ul>
      {tip && (
        <div className="chart-tip" style={{ left: tip.x, top: tip.y }} role="tooltip">
          <strong>{tip.value}</strong>
          <span>{tip.label}</span>
          <span>{tip.share}</span>
        </div>
      )}
    </div>
  );
}

// The same numbers as a table, for reading without hovering.
function LossTable({ rows, present }) {
  return (
    <div className="mini-table-wrap">
      <table className="mini-table">
        <thead>
          <tr>
            <th>Warehouse</th>
            {present.map((pattern) => (
              <th key={pattern} className="right">
                {patternShort(pattern)}
              </th>
            ))}
            <th className="right">Total</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td title={row.name}>{row.city}</td>
              {present.map((pattern) => {
                const part = row.parts.find((p) => p.pattern === pattern);
                return (
                  <td key={pattern} className="right num">
                    {part ? formatMoney(part.value) : "–"}
                  </td>
                );
              })}
              <td className="right num strong">{formatMoney(row.total)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ---- Live alerts -------------------------------------------------------------------------

function AlertsFeed() {
  const { warehouse: chosen } = useFilter();
  const { data, error, loading } = useApi(
    withWarehouse(`/alerts?limit=${FEED_ROWS}`, chosen),
    10000,
  );
  const { product, warehouse } = useNames();
  return (
    <Panel
      className="span-4"
      title="Live alerts"
      loading={loading}
      shape="feed"
      error={error}
      action={<PanelLink href="#alerts">View all</PanelLink>}
    >
      {data?.length ? (
        <ul className="feed">
          {data.map((a) => (
            <li key={a.alert_id} className="feed-item">
              <span className="feed-dot" aria-hidden="true" />
              <div className="feed-text">
                <p className="feed-title" title={a.product_id}>
                  {product(a.product_id) ?? a.product_id}
                </p>
                <p className="feed-meta">
                  {cityName(warehouse(a.warehouse_id)) ?? a.warehouse_id} · {whatHappened(a)}
                </p>
              </div>
              <div className="feed-side">
                <span className="risk-pill">{formatPercent(a.risk_score)}</span>
                <span className="feed-time">{formatAgo(a.created_at)}</span>
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No alerts yet.</p>
      )}
    </Panel>
  );
}

// ---- Top risks ---------------------------------------------------------------------------

function TopRisks() {
  const { warehouse: chosen } = useFilter();
  const { data, error, loading } = useApi(
    withWarehouse(`/risk-scores?limit=${PREVIEW_ROWS}`, chosen),
  );
  const { product, warehouse } = useNames();
  const { caseFor } = useContext(CaseContext);
  return (
    <Panel
      className="span-7"
      title="Top risks, next 30 days"
      loading={loading}
      shape="table"
      error={error}
      action={<PanelLink href="#risks">View all</PanelLink>}
    >
      <div className="mini-table-wrap">
        <table className="mini-table">
          <thead>
            <tr>
              <th className="col-rank">#</th>
              <th>Product</th>
              <th className="col-risk">Risk</th>
              <th>Agent</th>
            </tr>
          </thead>
          <tbody>
            {(data ?? []).map((r) => {
              const found = caseFor("risk_score", `${r.warehouse_id}:${r.product_id}`);
              return (
                <tr key={`${r.warehouse_id}-${r.product_id}`}>
                  <td>
                    <span className={`rank${r.risk_rank <= 3 ? " rank-top" : ""}`}>
                      {r.risk_rank}
                    </span>
                  </td>
                  <td>
                    <span className="cell-title">{product(r.product_id) ?? r.product_id}</span>
                    <span className="cell-sub">
                      {cityName(warehouse(r.warehouse_id)) ?? r.warehouse_id}
                    </span>
                  </td>
                  <td>
                    <div className="bar">
                      <span className="bar-track">
                        <span className="bar-fill" style={{ width: formatPercent(r.risk_score) }} />
                      </span>
                      <span>{formatPercent(r.risk_score)}</span>
                    </div>
                  </td>
                  <td>
                    {found ? (
                      <PatternChip pattern={found.pattern} />
                    ) : (
                      <span className="cell-sub">Not investigated</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </Panel>
  );
}

// ---- Latest agent cases ------------------------------------------------------------------

function LatestCases() {
  const { cases, loading } = useContext(CaseContext);
  const { warehouse: chosen } = useFilter();
  const { product, warehouse } = useNames();
  const nameText = useNameText();
  const latest = cases
    .filter((c) => !chosen || c.warehouse_id === chosen)
    .sort((a, b) => new Date(b.finished_at) - new Date(a.finished_at))
    .slice(0, 5);

  const subject = (c) => {
    if (c.subject_type === "risk_score") {
      const city = cityName(warehouse(c.warehouse_id)) ?? c.warehouse_id;
      return `${product(c.product_id) ?? c.product_id} · ${city}`;
    }
    if (c.subject_type === "alert") return `Live alert #${c.subject_id}`;
    return `Finding ${c.subject_id}`;
  };

  return (
    <Panel
      className="span-5"
      title="Latest agent cases"
      loading={loading && !cases.length}
      shape="feed"
      action={<PanelLink href="#agents">View all</PanelLink>}
    >
      {latest.length ? (
        <ul className="case-list">
          {latest.map((c) => (
            <li key={`${c.subject_type}|${c.subject_id}`}>
              <a className="case-item" href="#agents">
                <span className="case-item-head">
                  <span className="cell-title">{subject(c)}</span>
                  <span className="feed-time">{formatAgo(c.finished_at)}</span>
                </span>
                <span className="case-item-cause">{nameText(c.likely_cause)}</span>
                <span className="case-item-tags">
                  <PatternChip pattern={c.pattern} />
                  <ConfidencePill level={c.confidence} />
                </span>
              </a>
            </li>
          ))}
        </ul>
      ) : (
        <p className="muted">No cases yet.</p>
      )}
    </Panel>
  );
}
