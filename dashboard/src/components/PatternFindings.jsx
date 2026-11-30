import { useApi } from "../api";
import { AgentResult } from "../cases";
import { findingPlace, formatMoney, formatNumber, patternLabel } from "../format";
import { useNames, useNameText } from "../names";
import Panel from "./Panel";

// How stock is being lost: one card per pattern finding (T10), biggest loss first, each with
// the agent's result at the bottom (T33).
export default function PatternFindings() {
  const { data, error, loading } = useApi("/findings?limit=200");
  const names = useNames();
  const nameText = useNameText();
  const patterns = (data ?? [])
    .filter((f) => f.level !== "product")
    .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));

  return (
    <Panel
      title="How stock is being lost"
      subtitle="Past losses grouped into patterns by detection, with what the agent found for each"
      loading={loading}
      error={error}
    >
      <div className="pattern-grid">
        {patterns.map((f) => (
          <article className="pattern" data-pattern={f.pattern} key={f.finding_id}>
            <span className="chip" data-pattern={f.pattern}>
              {patternLabel(f.pattern)}
            </span>
            {/* T48: the loss as the card's headline; only the athletic style shows it. */}
            <p className="pattern-value">
              {formatMoney(f.value)} <span>lost</span>
            </p>
            <h3 className="place">{findingPlace(f, names)}</h3>
            <p>{nameText(f.evidence)}</p>
            <div className="pattern-stats">
              <span className="pattern-stat-value">
                <strong>{formatMoney(f.value)}</strong> lost
              </span>
              <span>{formatNumber(f.units)} units</span>
              <span>
                {f.first_date} → {f.last_date}
              </span>
            </div>
            <AgentResult type="finding" id={f.finding_id} />
          </article>
        ))}
        {patterns.length === 0 && <p className="muted">No patterns found.</p>}
      </div>
    </Panel>
  );
}
