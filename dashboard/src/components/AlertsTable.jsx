import { useApi } from "../api";
import { formatDateTime, formatPercent } from "../format";
import { Status } from "./Panel";
import { ShowMore, useFirstRows } from "./ShowMore";

const REFRESH_MS = 10000;

// Live alerts from the stream (T14), newest first, refreshed every 10 seconds. Shown inside
// DataTabs.
export default function AlertsTable() {
  const { data, error, loading } = useApi("/alerts?limit=20", REFRESH_MS);
  const rows = useFirstRows(data);
  return (
    <>
      <p className="tab-intro">
        Short counts and write-offs at high-risk products, as they happen. Refreshes every 10
        seconds.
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
                  <tr key={a.alert_id}>
                    <td>{formatDateTime(a.created_at)}</td>
                    <td>
                      <span className={`pill pill-${a.event_type}`}>
                        {a.event_type === "counted" ? "short count" : "write-off"}
                      </span>
                    </td>
                    <td>
                      <strong>
                        {a.warehouse_id} · {a.product_id}
                      </strong>
                    </td>
                    <td className="right">{a.quantity}</td>
                    <td className="right">
                      <span className="risk-pill">{formatPercent(a.risk_score)}</span>
                    </td>
                    <td className="muted-cell">{a.event_id}</td>
                  </tr>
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
