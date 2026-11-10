import { useApi } from "../api";
import { findingPlace, formatMoney, formatNumber, patternLabel } from "../format";
import Panel from "./Panel";

// How stock is being lost: one card per pattern finding (T10), biggest loss first.
export default function PatternFindings() {
  const { data, error, loading } = useApi("/findings?limit=200");
  const patterns = (data ?? [])
    .filter((f) => f.level !== "product")
    .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));

  return (
    <Panel
      title="How stock is being lost"
      subtitle="Patterns found by detection, with the evidence for each"
      loading={loading}
      error={error}
      wide
    >
      <div className="pattern-grid">
        {patterns.map((f) => (
          <article className="pattern" data-pattern={f.pattern} key={f.finding_id}>
            <span className="chip" data-pattern={f.pattern}>
              {patternLabel(f.pattern)}
            </span>
            <h3 className="place">{findingPlace(f)}</h3>
            <p>{f.evidence}</p>
            <div className="pattern-stats">
              <span>
                <strong>{formatMoney(f.value)}</strong> lost
              </span>
              <span>{formatNumber(f.units)} units</span>
              <span>
                {f.first_date} → {f.last_date}
              </span>
            </div>
          </article>
        ))}
        {patterns.length === 0 && <p className="muted">No patterns found.</p>}
      </div>
    </Panel>
  );
}
