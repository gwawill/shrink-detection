import { Fragment } from "react";
import { useApi } from "../api";
import { AgentResult } from "../cases";
import { formatMoney, formatNumber, patternLabel } from "../format";
import { Place } from "../names";
import { Status } from "./Panel";
import { ShowMore, useFirstRows } from "./ShowMore";

// Where stock is lost: the products whose counts keep coming up short (T09), with the pattern
// that explains each one (T10), and the agent's result or an Investigate button (T35). Shown
// inside DataTabs.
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
        <table>
          <thead>
            <tr>
              <th>Where</th>
              <th>Why</th>
              <th className="right">Short counts</th>
              <th className="right">Units</th>
              <th className="right">Value</th>
              <th>Period</th>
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
                  </td>
                  <td>
                    <span className="chip" data-pattern={f.pattern}>
                      {patternLabel(f.pattern)}
                    </span>
                  </td>
                  <td className="right">{formatNumber(f.events)}</td>
                  <td className="right">{formatNumber(f.units)}</td>
                  <td className="right">
                    <strong>{formatMoney(f.value)}</strong>
                  </td>
                  <td className="muted-cell">
                    {f.first_date} → {f.last_date}
                  </td>
                </tr>
                <tr className="agent-row">
                  <td colSpan={6}>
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
