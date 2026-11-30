import { Fragment } from "react";
import { useApi } from "../api";
import { AgentResult } from "../cases";
import { formatPercent } from "../format";
import { Named, useNames } from "../names";
import { Status } from "./Panel";
import { ShowMore, useFirstRows } from "./ShowMore";

// Where stock will be lost next: the risk model's top 20 (T11), each with the agent's result
// underneath (T33). Shown inside DataTabs.
export default function RiskTable() {
  const { data, error, loading } = useApi("/risk-scores?limit=20");
  const { product, warehouse } = useNames();
  const rows = useFirstRows(data);
  const version = data?.[0]?.model_version;
  return (
    <>
      <p className="tab-intro">
        A prediction: the chance that each product loses 3 or more units in the next 30 days
        {version ? `, from risk model version ${version}` : ""}. Under each one, the agent says
        whether the evidence backs it up.
      </p>
      <Status loading={loading} error={error}>
        <table className="risk-list">
          <thead>
            <tr>
              <th className="col-rank">#</th>
              <th>Warehouse</th>
              <th>Product</th>
              <th className="col-bar">Risk</th>
            </tr>
          </thead>
          <tbody>
            {rows.shown.map((r) => (
              <Fragment key={`${r.warehouse_id}-${r.product_id}`}>
                <tr className="has-agent">
                  <td>
                    <span className={`rank${r.risk_rank <= 3 ? " rank-top" : ""}`}>
                      {r.risk_rank}
                    </span>
                  </td>
                  <td>
                    <Named name={warehouse(r.warehouse_id)} id={r.warehouse_id} />
                  </td>
                  <td>
                    <strong>
                      <Named name={product(r.product_id)} id={r.product_id} />
                    </strong>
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
                <tr className="agent-row">
                  <td colSpan={4}>
                    <AgentResult type="risk_score" id={`${r.warehouse_id}:${r.product_id}`} />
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
