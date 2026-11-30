import { Fragment } from "react";
import { useApi } from "../api";
import { AgentResult } from "../cases";
import { formatMoney, formatNumber, patternLabel } from "../format";
import { Place } from "../names";
import { Status } from "./Panel";
import { ShowMore, useFirstRows } from "./ShowMore";

// Where stock is lost: the products whose counts keep coming up short (T09), with the pattern
// that explains each one (T10), and the agent's result or an Investigate button (T35). Shown
// inside DataTabs. Since T50 each row has two parts: where (with the pattern and the details
// underneath) and the money lost.
export default function ProductFindings() {
  const { data, error, loading } = useApi("/findings?level=product&limit=25");
  const rows = useFirstRows(data);
  return (
    <>
      <p className="tab-intro">
        Past losses: products whose stock counts came up short, with the pattern that explains each
        one, biggest loss first.
      </p>
      <Status loading={loading} error={error}>
        <table className="result-list">
          <thead>
            <tr>
              <th>Where</th>
              <th className="right">Lost</th>
            </tr>
          </thead>
          <tbody>
            {rows.shown.map((f) => (
              <Fragment key={f.finding_id}>
                <tr className="has-agent">
                  <td>
                    <strong>
                      <Place warehouseId={f.warehouse_id} productId={f.product_id} />
                    </strong>
                    <span className="row-meta">
                      <span className="chip" data-pattern={f.pattern}>
                        {patternLabel(f.pattern)}
                      </span>
                      <span>
                        {formatNumber(f.events)} short counts · {formatNumber(f.units)} units ·{" "}
                        {f.first_date} → {f.last_date}
                      </span>
                    </span>
                  </td>
                  <td className="right">
                    <span className="row-value">{formatMoney(f.value)}</span>
                  </td>
                </tr>
                <tr className="agent-row">
                  <td colSpan={2}>
                    <AgentResult type="finding" id={f.finding_id} />
                  </td>
                </tr>
              </Fragment>
            ))}
          </tbody>
        </table>
        <ShowMore {...rows} />
      </Status>
    </>
  );
}
