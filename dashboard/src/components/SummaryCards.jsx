// The headline numbers across the top (D2). They answer one question in five seconds:
// how bad is it, and where should I look? So each card is simple: a label, one big number, one
// meaningful line, and a link to the page with the detail (since E1, each card opens a page).
//
// Only one card has a small bar, because only there does it add something the number cannot:
// the split of the money lost between the patterns. Since E2 the last card counts the agents'
// case files, and the pattern count moved into the first card's note.
//
// Since F2 the first card shows the trend: the money lost in the last four weeks, its change
// against the four weeks before, and a sparkline of that four-week total over the history
// (from /trend). The all-time card next to it counts only the losses the patterns explain, so
// it is named that way.
//
// Since G1 every card follows the overview's warehouse filter: /summary is asked for that
// warehouse's numbers, the trend is that warehouse's, and only its case files are counted.
//
// Since H2 (midnight glass) each card's label has a small coloured icon, and every card ends
// in a small chart: the trend's sparkline, the split by pattern, the top risk as a meter, the
// alerts per warehouse as tiny bars, and the case files split into named and unknown.
//
// The numbers come from /summary, the case count from /cases, and alerts per warehouse from
// /map (the same request the "Loss by warehouse" chart makes, so it is shared). They count up once when they
// first appear (unless the computer asks for less motion).
import { useContext, useEffect, useRef, useState } from "react";
import { useApi } from "../api";
import { CaseContext } from "../cases";
import {
  cityName,
  formatAgo,
  formatDateTime,
  formatMoney,
  formatNumber,
  formatPercent,
  PATTERN_ORDER,
  patternLabel,
} from "../format";
import { useFilter } from "../filter";
import { useNames } from "../names";
import { withWarehouse } from "../scope.js";
import { PERIOD_WEEKS, useTrend } from "../trend";
import { Delta, Sparkline } from "./TrendChart";
import Icon from "../icons";

const COUNT_UP_MS = 900;
const RECENT_ALERT_MINUTES = 60; // an alert newer than this makes the card's dot pulse

export default function SummaryCards() {
  const { warehouse: chosen } = useFilter(); // G1: one warehouse, or null for all
  const { data, error } = useApi(withWarehouse("/summary", chosen), 15000);
  const { data: map } = useApi("/map", 30000); // H2: alerts per warehouse, for the tiny bars
  const { product, warehouse } = useNames(); // before any early return: hooks always run
  const { cases: allCases } = useContext(CaseContext); // E2: the agents' case files
  const trend = useTrend(chosen); // F2: losses week by week
  if (error) return <p className="error">Could not reach the API: {error}</p>;
  if (!data) return <CardsLoading />;

  // In the fixed pattern order, so the bar's colours match the chart below (E2).
  const patterns = [...data.patterns].sort(
    (a, b) => PATTERN_ORDER.indexOf(a.pattern) - PATTERN_ORDER.indexOf(b.pattern),
  );
  const lost = patterns.reduce((sum, p) => sum + p.value, 0);
  const units = patterns.reduce((sum, p) => sum + p.units, 0);
  const top = data.riskiest[0];
  const city = (id) => cityName(warehouse(id)) ?? id;
  const cases = chosen ? allCases.filter((c) => c.warehouse_id === chosen) : allCases;
  const named = cases.filter((c) => c.pattern && c.pattern !== "unknown").length;

  return (
    <div className="cards">
      <TrendCard trend={trend} />

      <Card
        kind="loss"
        icon="layers"
        href="#patterns"
        cta="See the patterns"
        label="Explained by patterns"
        value={<CountUp value={lost} format={formatMoney} />}
        note={`${formatNumber(units)} units · ${patterns.length} loss pattern${patterns.length === 1 ? "" : "s"}`}
      >
        <ShareBar patterns={patterns} total={lost} />
      </Card>

      <Card
        kind="risk"
        icon="warning"
        href="#risks"
        cta="See all risks"
        label="Highest risk now"
        value={top ? (product(top.product_id) ?? top.product_id) : "–"}
        valueIsText
        note={
          top
            ? `${city(top.warehouse_id)} · ${formatPercent(top.risk_score)} chance of loss in 30 days`
            : "No risk scores yet"
        }
      >
        {top && <RiskMeter score={top.risk_score} />}
      </Card>

      <Card
        kind="alerts"
        icon="bell"
        href="#alerts"
        cta="See the alerts"
        label="Live alerts"
        value={<CountUp value={data.alerts} format={formatNumber} />}
        note={<LastAlert at={data.latest_alert_at} />}
      >
        <AlertBars warehouses={map?.warehouses ?? []} chosen={chosen} city={city} />
      </Card>

      <Card
        kind="agents"
        icon="spark"
        href="#agents"
        cta="See agent activity"
        label="Agent cases"
        value={<CountUp value={cases.length} format={formatNumber} />}
        note={
          cases.length
            ? `${formatNumber(named)} named a pattern · ${formatNumber(cases.length - named)} unknown`
            : "Nothing investigated yet"
        }
      >
        <CaseBar named={named} total={cases.length} />
      </Card>
    </div>
  );
}

// One card: the whole card is a link to its page. Since F3 the call to action is a small arrow
// in the top corner that shows on hover (screen readers still hear the words).
function Card({ kind, icon, href, cta, label, value, valueIsText, note, children }) {
  return (
    <a className={`card card-${kind}`} href={href}>
      <span className="card-label">
        {icon && (
          <span className="card-icon">
            <Icon name={icon} />
          </span>
        )}
        {label}
      </span>
      <span
        className={`card-value${valueIsText ? " card-value-text" : ""}`}
        title={valueIsText && typeof value === "string" ? value : undefined}
      >
        {value}
      </span>
      <span className="card-note">{note}</span>
      {children}
      <span className="card-arrow" aria-hidden="true">
        ↗
      </span>
      <span className="sr-only">{cta}</span>
    </a>
  );
}

// F2: the last four weeks' loss, its change, and how the four-week total moved over time.
function TrendCard({ trend }) {
  const { weeks, period } = trend;
  if (!weeks.length) {
    return (
      <Card
        kind="trend"
        icon="trend"
        href="#losses"
        cta="See the products"
        label={`Lost, last ${PERIOD_WEEKS} weeks`}
        value="–"
        note={trend.loading ? "Loading the weekly history…" : "No weekly history published yet"}
      />
    );
  }
  return (
    <Card
      kind="trend"
      icon="trend"
      href="#losses"
      cta="See the products"
      label={`Lost, last ${PERIOD_WEEKS} weeks`}
      value={
        <span className="card-figure">
          <CountUp value={period.last} format={formatMoney} />
          <Delta change={period.change} />
        </span>
      }
      note={`vs ${formatMoney(period.previous)} the ${PERIOD_WEEKS} weeks before`}
    >
      <Sparkline
        values={weeks.map((w) => w.rolling)}
        label={`Four-week loss over the last ${weeks.length} weeks`}
      />
    </Card>
  );
}

// A thin bar split into each pattern's share of the money lost; hover a part for its amount.
function ShareBar({ patterns, total }) {
  if (!total) return null;
  return (
    <span className="share-bar" role="img" aria-label="Money lost by pattern">
      {patterns.map((p) => (
        <span
          key={p.pattern}
          className="share-seg"
          data-pattern={p.pattern}
          style={{ flexGrow: p.value }}
          title={`${patternLabel(p.pattern)}: ${formatMoney(p.value)} (${formatPercent(p.value / total)})`}
        />
      ))}
    </span>
  );
}

// H2: the top product's chance of loss as a short meter, filled to that share.
function RiskMeter({ score }) {
  return (
    <span className="card-meter" role="img" aria-label={`${formatPercent(score)} chance of loss`}>
      <span className="card-meter-fill" style={{ width: `${Math.min(1, score) * 100}%` }} />
    </span>
  );
}

// H2: one tiny bar per warehouse, its height that warehouse's live alerts. With a warehouse
// chosen in the filter, the others fade, as in "Loss by warehouse". Hover a bar for its count.
function AlertBars({ warehouses, chosen, city }) {
  const max = Math.max(0, ...warehouses.map((w) => w.alerts));
  if (!max) return null;
  return (
    <span className="mini-bars" role="img" aria-label="Live alerts by warehouse">
      {warehouses.map((w) => (
        <span
          key={w.warehouse_id}
          className={`mini-bar${chosen && chosen !== w.warehouse_id ? " is-faded" : ""}`}
          style={{ height: `${Math.max(8, (w.alerts / max) * 100)}%` }}
          title={`${city(w.warehouse_id)}: ${formatNumber(w.alerts)} alert${w.alerts === 1 ? "" : "s"}`}
        />
      ))}
    </span>
  );
}

// H2: the case files split into those that named a pattern and those that did not.
function CaseBar({ named, total }) {
  if (!total) return null;
  return (
    <span className="share-bar" role="img" aria-label={`${named} of ${total} named a pattern`}>
      {named > 0 && (
        <span
          className="share-seg case-named"
          style={{ flexGrow: named }}
          title={`Named a pattern: ${formatNumber(named)}`}
        />
      )}
      {total - named > 0 && (
        <span
          className="share-seg case-unknown"
          style={{ flexGrow: total - named }}
          title={`No known pattern: ${formatNumber(total - named)}`}
        />
      )}
    </span>
  );
}

// "Last alert 12 min ago", with a pulsing dot while alerts are recent. It updates every minute.
function LastAlert({ at }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 60000);
    return () => clearInterval(timer);
  }, []);
  if (!at) return "No alerts yet";
  const recent = now - new Date(at).getTime() < RECENT_ALERT_MINUTES * 60000;
  return (
    <span className="last-alert" title={formatDateTime(at)}>
      <span className={`last-alert-dot${recent ? " is-recent" : ""}`} aria-hidden="true" />
      Last alert {formatAgo(at, now)}
    </span>
  );
}

// A number that counts up from zero the first time it appears, then shows later updates
// straight away. Skipped for people who ask their computer for less motion.
function CountUp({ value, format }) {
  const [shown, setShown] = useState(value);
  const started = useRef(false);
  useEffect(() => {
    const calm = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (started.current || calm || typeof value !== "number") {
      setShown(value);
      return undefined;
    }
    started.current = true;
    let frame;
    const begin = performance.now();
    const step = (time) => {
      const t = Math.min(1, (time - begin) / COUNT_UP_MS);
      const eased = 1 - (1 - t) ** 3; // fast at first, gently settling
      setShown(value * eased);
      if (t < 1) frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  }, [value]);
  const rounded = typeof shown === "number" ? Math.round(shown) : shown;
  return format(rounded);
}

// Four shimmering placeholders while the numbers load.
function CardsLoading() {
  return (
    <div className="cards" aria-label="Loading">
      {[0, 1, 2, 3, 4].map((i) => (
        <div className="card card-loading" key={i}>
          <span className="skeleton skeleton-dark" style={{ width: "40%" }} />
          <span className="skeleton skeleton-dark skeleton-big" style={{ width: "70%" }} />
          <span className="skeleton skeleton-dark" style={{ width: "55%" }} />
        </div>
      ))}
    </div>
  );
}
