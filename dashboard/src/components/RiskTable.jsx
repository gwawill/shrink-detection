import { Fragment, useContext } from "react";
import { useApi } from "../api";
import { AgentResult, CaseContext } from "../cases";
import { formatPercent } from "../format";
import { Named, useNames } from "../names";
import { Status } from "./Panel";
import { ShowMore, useFirstRows } from "./ShowMore";
import { NoMatches, SortHeader, Toolbar, useTable } from "./TableControls";

// Where stock will be lost next: the risk model's top 20 (T11), each with the agent's result
// underneath (T33). Shown inside DataTabs. Since D3: search by product or warehouse, filter by
// whether the agent has investigated it, and sort any column.
export default function RiskTable() {
  const { data, error, loading } = useApi("/risk-scores?limit=20");
  const { product, warehouse } = useNames();
  const { caseFor } = useContext(CaseContext);
  const investigated = (r) => Boolean(caseFor("risk_score", `${r.warehouse_id}:${r.product_id}`));
  const table = useTable(data, {
    searchText: (r) =>
      [product(r.product_id), r.product_id, warehouse(r.warehouse_id), r.warehouse_id].join(" "),
    filters: [
      { key: "investigated", label: "Investigated", test: investigated },
      { key: "open", label: "Not yet investigated", test: (r) => !investigated(r) },
    ],
    sorts: {
      rank: (r) => r.risk_rank,
      warehouse: (r) => warehouse(r.warehouse_id) ?? r.warehouse_id,
      product: (r) => product(r.product_id) ?? r.product_id,
      risk: (r) => r.risk_score,
    },
    defaultSort: { key: "rank", direction: "asc" },
  });
  const rows = useFirstRows(table.rows);
  const version = data?.[0]?.model_version;
  return (
    <>
      <p className="tab-intro">
        A prediction: the chance that each product loses 3 or more units in the next 30 days
        {version ? `, from risk model version ${version}` : ""}. Under each one, the agent says
        whether the evidence backs it up.
      </p>
      <Status loading={loading} error={error}>
        <Toolbar table={table} placeholder="Search products or warehouses" noun="products" />
        {table.rows.length === 0 ? (
          <NoMatches table={table} />
        ) : (
          <table className="risk-list">
            <thead>
              <tr>
                <SortHeader table={table} column="rank" className="col-rank">
                  #
                </SortHeader>
                <SortHeader table={table} column="warehouse">
                  Warehouse
                </SortHeader>
                <SortHeader table={table} column="product">
                  Product
                </SortHeader>
                <SortHeader table={table} column="risk" className="col-bar">
                  Risk
                </SortHeader>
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
                          <div
                            className="bar-fill"
                            style={{ width: formatPercent(r.risk_score) }}
                          />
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
        )}
        <ShowMore {...rows} />
      </Status>
    </>
  );
}
