import { useApi } from "../api";
import { formatPercent } from "../format";
import Panel from "./Panel";

// Where stock will be lost next: the risk model's top 20 (T11).
export default function RiskTable() {
  const { data, error, loading } = useApi("/risk-scores?limit=20");
  const version = data?.[0]?.model_version;
  return (
    <Panel
      title="Top risks, next 30 days"
      subtitle={version ? `Risk model version ${version}` : "Risk model"}
      loading={loading}
      error={error}
    >
      <table>
        <thead>
          <tr>
            <th>#</th>
            <th>Warehouse</th>
            <th>Product</th>
            <th>Risk</th>
          </tr>
        </thead>
        <tbody>
          {(data ?? []).map((r) => (
            <tr key={`${r.warehouse_id}-${r.product_id}`}>
              <td>
                <span className={`rank${r.risk_rank <= 3 ? " rank-top" : ""}`}>{r.risk_rank}</span>
              </td>
              <td>{r.warehouse_id}</td>
              <td>
                <strong>{r.product_id}</strong>
              </td>
              <td>
                <div className="bar" title={formatPercent(r.risk_score)}>
                  <div className="bar-track">
                    <div className="bar-fill" style={{ width: formatPercent(r.risk_score) }} />
                  </div>
                  <span>{formatPercent(r.risk_score)}</span>
                </div>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}
