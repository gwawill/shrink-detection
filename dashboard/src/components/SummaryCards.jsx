import { useApi } from "../api";
import { formatDateTime, formatMoney, formatNumber } from "../format";

// The headline numbers across the top.
export default function SummaryCards() {
  const { data, error } = useApi("/summary", 15000);
  if (error) return <p className="error">Could not reach the API: {error}</p>;
  if (!data) return <p className="muted">Loading…</p>;

  const lost = data.patterns.reduce((sum, p) => sum + p.value, 0);
  const units = data.patterns.reduce((sum, p) => sum + p.units, 0);
  const top = data.riskiest[0];
  const cards = [
    {
      key: "loss",
      label: "Stock lost (explained)",
      value: formatMoney(lost),
      note: `${formatNumber(units)} units`,
    },
    {
      key: "patterns",
      label: "Loss patterns found",
      value: data.patterns.length,
      note: `${data.findings} findings in total`,
    },
    {
      key: "risk",
      label: "Highest risk now",
      value: top ? `${top.warehouse_id} · ${top.product_id}` : "–",
      note: top ? `${Math.round(top.risk_score * 100)}% risk next 30 days` : "",
    },
    {
      key: "alerts",
      label: "Live alerts",
      value: data.alerts,
      note: `last ${formatDateTime(data.latest_alert_at)}`,
    },
  ];
  return (
    <div className="cards">
      {cards.map((card) => (
        <div className={`card card-${card.key}`} key={card.key}>
          <span className="card-label">{card.label}</span>
          <span className="card-value">{card.value}</span>
          <span className="muted">{card.note}</span>
        </div>
      ))}
    </div>
  );
}
