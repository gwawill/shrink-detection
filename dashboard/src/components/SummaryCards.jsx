// The headline numbers across the top (D2). The hero answers one question in five seconds:
// how bad is it, and where should I look? So each card is simple: a label, one big number, one
// meaningful line, and a link to the section with the detail. The detail itself lives in the
// sections below (map, patterns, risk and alert tables), not here.
//
// Only one card has a chart, because only there does a chart add something the number cannot:
// the split of the money lost between the patterns.
//
// Everything comes from /summary, as before. Numbers count up once when they first appear
// (unless the computer asks for less motion).
import { useEffect, useRef, useState } from "react";
import { useApi } from "../api";
import {
  formatAgo,
  formatDateTime,
  formatMoney,
  formatNumber,
  formatPercent,
  patternLabel,
  patternShort,
} from "../format";
import { useNames } from "../names";

const COUNT_UP_MS = 900;
const RECENT_ALERT_MINUTES = 60; // an alert newer than this makes the card's dot pulse

export default function SummaryCards() {
  const { data, error } = useApi("/summary", 15000);
  const { product, warehouse } = useNames(); // before any early return: hooks always run
  if (error) return <p className="error">Could not reach the API: {error}</p>;
  if (!data) return <CardsLoading />;

  const patterns = [...data.patterns].sort((a, b) => b.value - a.value);
  const lost = patterns.reduce((sum, p) => sum + p.value, 0);
  const units = patterns.reduce((sum, p) => sum + p.units, 0);
  const biggest = patterns[0];
  const top = data.riskiest[0];
  // "Nike Reno Distribution Center" -> "Reno"; any other name is shown as it is.
  const city = (id) => {
    const name = warehouse(id);
    return name?.match(/(\S+) Distribution Center$/)?.[1] ?? name ?? id;
  };

  return (
    <div className="cards">
      <Card
        kind="loss"
        href="#patterns"
        cta="See the patterns"
        label="Stock lost"
        value={<CountUp value={lost} format={formatMoney} />}
        note={`${formatNumber(units)} units, explained by detection`}
      >
        <ShareBar patterns={patterns} total={lost} />
      </Card>

      <Card
        kind="patterns"
        href="#patterns"
        cta="See the patterns"
        label="Loss patterns"
        value={<CountUp value={patterns.length} format={formatNumber} />}
        note={
          biggest
            ? `Biggest: ${patternShort(biggest.pattern).toLowerCase()} · ${formatPercent(biggest.value / lost)}`
            : "None found yet"
        }
      />

      <Card
        kind="risk"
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
      />

      <Card
        kind="alerts"
        href="#alerts"
        cta="See the alerts"
        label="Live alerts"
        value={<CountUp value={data.alerts} format={formatNumber} />}
        note={<LastAlert at={data.latest_alert_at} />}
      />
    </div>
  );
}

// One card: the whole card is a link to its section, with a small call to action at the
// bottom and an arrow that slides in on hover.
function Card({ kind, href, cta, label, value, valueIsText, note, children }) {
  return (
    <a className={`card card-${kind}`} href={href}>
      <span className="card-label">{label}</span>
      <span
        className={`card-value${valueIsText ? " card-value-text" : ""}`}
        title={valueIsText && typeof value === "string" ? value : undefined}
      >
        {value}
      </span>
      <span className="card-note">{note}</span>
      {children}
      <span className="card-cta">
        {cta}
        <span className="card-arrow" aria-hidden="true">
          →
        </span>
      </span>
    </a>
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
      {[0, 1, 2, 3].map((i) => (
        <div className="card card-loading" key={i}>
          <span className="skeleton skeleton-dark" style={{ width: "40%" }} />
          <span className="skeleton skeleton-dark skeleton-big" style={{ width: "70%" }} />
          <span className="skeleton skeleton-dark" style={{ width: "55%" }} />
        </div>
      ))}
    </div>
  );
}
