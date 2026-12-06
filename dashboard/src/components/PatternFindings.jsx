import { useApi } from "../api";
import { useFilter } from "../filter";
import { NoneAtWarehouse } from "./FilterBar";
import { AgentResult } from "../cases";
import { findingPlace, formatMoney, formatNumber, patternLabel } from "../format";
import { useNames, useNameText } from "../names";
import { Status } from "./Panel";
import { withWarehouse } from "../scope.js";

// How stock is being lost: one card per pattern finding (T10), biggest loss first, each with
// the agent's result under it (T33). Since F3 the cards sit straight on the page, not inside
// another box: the page's title already says what they are.
export default function PatternFindings() {
  const { warehouse: chosen } = useFilter(); // G3: one warehouse, or all
  const { data, error, loading } = useApi(withWarehouse("/findings?limit=200", chosen));
  const names = useNames();
  const nameText = useNameText();
  const patterns = (data ?? [])
    .filter((f) => f.level !== "product")
    .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));

  return (
    <Status loading={loading} error={error} shape="cards">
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
        {patterns.length === 0 &&
          (chosen ? (
            <NoneAtWarehouse noun="loss patterns" />
          ) : (
            <p className="muted">No patterns found.</p>
          ))}
      </div>
    </Status>
  );
}
