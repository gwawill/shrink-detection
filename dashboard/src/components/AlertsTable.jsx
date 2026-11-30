import { Fragment } from "react";
import { useApi } from "../api";
import { AgentResult } from "../cases";
import { formatDateTime, formatPercent } from "../format";
import { Place } from "../names";
import { Status } from "./Panel";
import { ShowMore, useFirstRows } from "./ShowMore";

const REFRESH_MS = 10000;

// What an alert's event was, in a few words. A count's quantity is the number counted; a
// write-off's quantity is negative (units taken off the books).
function whatHappened(alert) {
  if (alert.event_type === "counted") return `Short count · ${alert.quantity} counted`;
  return `Write-off · ${Math.abs(alert.quantity)} units`;
}

// Live alerts from the stream (T14), newest first, refreshed every 10 seconds, each with the
// agent's result underneath (T33). Shown inside DataTabs. Since T50 it has three columns:
// where, what happened (and when), and the risk.
export default function AlertsTable() {
  const { data, error, loading } = useApi("/alerts?limit=20", REFRESH_MS);
  const rows = useFirstRows(data);
  return (
    <>
      <p className="tab-intro">
        Losses that just happened: short counts and write-offs at products whose risk is 80% or
        more. Under each one, the agent says whether it is part of a pattern or a one-off. Refreshes
        every 10 seconds.
      </p>
      <Status loading={loading} error={error}>
        {rows.total === 0 ? (
          <p className="muted">No alerts yet. Run the live consumer to score new events.</p>
        ) : (
          <>
            <table className="result-list">
              <thead>
                <tr>
                  <th>Where</th>
                  <th>What happened</th>
                  <th className="right">Risk</th>
                </tr>
              </thead>
              <tbody>
                {rows.shown.map((a) => (
                  <Fragment key={a.alert_id}>
                    <tr className="has-agent">
                      <td>
                        <strong>
                          <Place warehouseId={a.warehouse_id} productId={a.product_id} />
                        </strong>
                      </td>
                      <td>
                        <span className="row-what">{whatHappened(a)}</span>
                        <span className="row-meta">{formatDateTime(a.created_at)}</span>
                      </td>
                      <td className="right">
                        <span className="risk-pill">{formatPercent(a.risk_score)}</span>
                      </td>
                    </tr>
                    <tr className="agent-row">
                      <td colSpan={3}>
                        <AgentResult type="alert" id={String(a.alert_id)} />
                      </td>
                    </tr>
                  </Fragment>
                ))}
              </tbody>
            </table>
            <ShowMore {...rows} />
          </>
        )}
      </Status>
    </>
  );
}
