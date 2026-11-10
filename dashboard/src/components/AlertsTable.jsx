import { useApi } from "../api";
import { formatDateTime, formatPercent } from "../format";
import Panel from "./Panel";

const REFRESH_MS = 10000;

// Live alerts from the stream (T14), newest first, refreshed every 10 seconds.
export default function AlertsTable() {
  const { data, error, loading } = useApi("/alerts?limit=20", REFRESH_MS);
  return (
    <Panel
      title="Live alerts"
      subtitle="Short counts and write-offs at high-risk products · refreshes every 10 s"
      loading={loading}
      error={error}
    >
      {data?.length === 0 ? (
        <p className="muted">No alerts yet. Run the live consumer to score new events.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Raised</th>
              <th>Event</th>
              <th>Where</th>
              <th className="right">Qty</th>
              <th className="right">Risk</th>
            </tr>
          </thead>
          <tbody>
            {(data ?? []).map((a) => (
              <tr key={a.alert_id}>
                <td>{formatDateTime(a.created_at)}</td>
                <td>
                  <span className={`pill pill-${a.event_type}`}>
                    {a.event_type === "counted" ? "short count" : "write-off"}
                  </span>
                  <span className="id">{a.event_id}</span>
                </td>
                <td>
                  {a.warehouse_id} · {a.product_id}
                </td>
                <td className="right">{a.quantity}</td>
                <td className="right">
                  <span className="risk-pill">{formatPercent(a.risk_score)}</span>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Panel>
  );
}
