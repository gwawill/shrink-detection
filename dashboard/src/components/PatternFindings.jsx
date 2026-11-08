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
          <article className="pattern" key={f.finding_id}>
            <h3>{patternLabel(f.pattern)}</h3>
            <p className="place">{findingPlace(f)}</p>
            <p>{f.evidence}</p>
            <p className="pattern-size">
              <strong>{formatMoney(f.value)}</strong> · {formatNumber(f.units)} units ·{" "}
              {f.first_date} to {f.last_date}
            </p>
          </article>
        ))}
        {patterns.length === 0 && <p className="muted">No patterns found.</p>}
      </div>
    </Panel>
  );
}
