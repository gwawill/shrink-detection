// The overview page (E2): the headline numbers, then a grid that answers "where should I look
// first?" on one screen. Each panel is a short preview with a link to its full page.
//
// Since G1 the warehouse filter (in the top bar since G3) narrows the whole page to one
// warehouse. Every panel reads the choice from useFilter(); "Loss by warehouse" keeps all its
// bars, to compare against, and fades the others. Since G4 clicking a warehouse there sets the
// filter ("drill-down"), and clicking it again shows all warehouses.
//
//   Insights (F4: what changed, where, why, and the next step, full width)
//   Loss over time (F2: weekly bars and a four-week average) | Loss by pattern (H3: a donut)
//   Risk funnel (H4) | Loss by warehouse (a chart) | Live alerts (the newest few)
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
import PatternDonut from "./PatternDonut";
import RiskFunnel from "./RiskFunnel";
import Icon from "../icons";
import SummaryCards from "./SummaryCards";
import LossOverTime from "./TrendChart";

const PREVIEW_ROWS = 6;
const FEED_ROWS = 5;

export default function Overview() {
  return (
    <>
      <SummaryCards />
      <div className="overview-grid">
        <Insights className="span-12" />
        <LossOverTime className="span-8" />
        <PatternDonut className="span-4" />
        <RiskFunnel className="span-4" />
        <LossChart />
        <AlertsFeed />
        <TopRisks />
        <LatestCases />
      </div>
    </>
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
  const { warehouse: chosen, setWarehouse } = useFilter();
  // G4: a click narrows the page to that warehouse; a second click undoes it.
  const pick = (id) => setWarehouse(chosen === id ? null : id);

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
      className="span-4"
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
        <StackedBars rows={rows} present={present} chosen={chosen} onPick={pick} />
      ) : (
        <LossTable rows={rows} />
      )}
    </Panel>
  );
}

function StackedBars({ rows, present, chosen, onPick }) {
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
      hint: chosen === row.id ? "Click to show all warehouses" : `Click to show only ${row.city}`,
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
            {/* G4: the name is a button, so the keyboard can drill down too. */}
            <button
              type="button"
              className="hbar-label"
              title={chosen === row.id ? "Show all warehouses" : `Show only ${row.city}`}
              aria-pressed={chosen === row.id}
              onClick={() => onPick(row.id)}
            >
              {row.city}
            </button>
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
                    onClick={() => onPick(row.id)}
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
          <span className="chart-tip-hint">{tip.hint}</span>
        </div>
      )}
    </div>
  );
}

// The same numbers as a table, for reading without hovering. Since H4 the panel is a third of
// the page wide, so the table runs down rather than across: each warehouse and its total, then
// one indented row per pattern with its amount and its share of that warehouse's loss.
function LossTable({ rows }) {
  return (
    <div className="mini-table-wrap">
      <table className="mini-table loss-table">
        <thead>
          <tr>
            <th>Warehouse and pattern</th>
            <th className="right">Lost</th>
            <th className="right">Share</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => [
            <tr key={row.id} className="loss-table-total">
              <td title={row.name}>{row.city}</td>
              <td className="right num strong">{formatMoney(row.total)}</td>
              <td />
            </tr>,
            ...row.parts.map((part) => (
              <tr key={`${row.id}-${part.pattern}`} className="loss-table-part">
                <td>
                  <span className="loss-table-key" data-pattern={part.pattern} aria-hidden="true" />
                  {patternShort(part.pattern)}
                </td>
                <td className="right num">{formatMoney(part.value)}</td>
                <td className="right num muted">{formatPercent(part.value / row.total)}</td>
              </tr>
            )),
          ])}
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
              {/* H4: a bell in a small tinted tile, in place of a dot. */}
              <span className="feed-icon" aria-hidden="true">
                <Icon name="bell" />
              </span>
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
