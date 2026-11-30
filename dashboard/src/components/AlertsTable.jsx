import { Fragment } from "react";
import { useApi } from "../api";
import { AgentResult } from "../cases";
import { formatDateTime, formatPercent } from "../format";
import { Place } from "../names";
import { Status } from "./Panel";
import { ShowMore, useFirstRows } from "./ShowMore";

const REFRESH_MS = 10000;

// Live alerts from the stream (T14), newest first, refreshed every 10 seconds, each with the
// agent's result underneath (T33). Shown inside DataTabs.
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
            <table>
              <thead>
                <tr>
                  <th>Raised</th>
                  <th>Event</th>
                  <th>Where</th>
                  <th className="right">Qty</th>
                  <th className="right">Risk</th>
                  <th>Event id</th>
                </tr>
              </thead>
              <tbody>
                {rows.shown.map((a) => (
                  <Fragment key={a.alert_id}>
                    <tr className="has-agent">
                      <td>{formatDateTime(a.created_at)}</td>
                      <td>
                        <span className={`pill pill-${a.event_type}`}>
                          {a.event_type === "counted" ? "short count" : "write-off"}
                        </span>
                      </td>
                      <td>
                        <strong>
                          <Place warehouseId={a.warehouse_id} productId={a.product_id} />
                        </strong>
                      </td>
                      <td className="right">{a.quantity}</td>
                      <td className="right">
                        <span className="risk-pill">{formatPercent(a.risk_score)}</span>
                      </td>
                      <td className="muted-cell">{a.event_id}</td>
                    </tr>
                    <tr className="agent-row">
                      <td colSpan={6}>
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
