import { useContext, useState } from "react";
import { useApi } from "../api";
import { useFilter } from "../filter";
import { NoneAtWarehouse } from "./FilterBar";
import { AgentResult, AgentVerdict, CaseContext } from "../cases";
import { formatPercent } from "../format";
import { useNames } from "../names";
import Drawer, { DrawerSection, Facts, rowProps } from "./Drawer";
import { Status } from "./Panel";
import { NoMatches, SortHeader, Toolbar, useTable } from "./TableControls";
import { withWarehouse } from "../scope.js";

// Where stock will be lost next: the risk model's top 20 (T11). Since D3: search by product or
// warehouse, filter by whether the agent has investigated it, and sort any column. Since E3
// each product is one line; clicking it opens a side panel with the details and the agent's
// result (T33), where "Investigate with AI" lives too.
export default function RiskTable() {
  const { warehouse: chosen } = useFilter(); // G3: one warehouse, or all
  const { data, error, loading } = useApi(withWarehouse("/risk-scores?limit=20", chosen));
  const { product, warehouse } = useNames();
  const { caseFor } = useContext(CaseContext);
  const [selected, setSelected] = useState(null); // "W3:P153" while its panel is open
  const key = (r) => `${r.warehouse_id}:${r.product_id}`;
  const investigated = (r) => Boolean(caseFor("risk_score", key(r)));
  const table = useTable(data, {
    searchText: (r) =>
      [product(r.product_id), r.product_id, warehouse(r.warehouse_id), r.warehouse_id].join(" "),
    filters: [
      { key: "investigated", label: "Investigated", test: investigated },
      { key: "open", label: "Not yet investigated", test: (r) => !investigated(r) },
    ],
    sorts: {
      rank: (r) => r.risk_rank,
      product: (r) => product(r.product_id) ?? r.product_id,
      risk: (r) => r.risk_score,
    },
    defaultSort: { key: "rank", direction: "asc" },
  });
  const version = data?.[0]?.model_version;
  const shown = (data ?? []).find((r) => key(r) === selected);

  return (
    <>
      <Status loading={loading} error={error} shape="table">
        <Toolbar table={table} placeholder="Search products or warehouses" noun="products" />
        {table.rows.length === 0 ? (
          table.total === 0 && chosen ? (
            <NoneAtWarehouse noun="risk scores" />
          ) : (
            <NoMatches table={table} />
          )
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <SortHeader table={table} column="rank" className="col-rank">
                    #
                  </SortHeader>
                  <SortHeader table={table} column="product">
                    Product
                  </SortHeader>
                  <SortHeader table={table} column="risk" className="col-bar">
                    Risk
                  </SortHeader>
                  <th className="hide-sm">Agent</th>
                </tr>
              </thead>
              <tbody>
                {table.rows.map((r) => (
                  <tr key={key(r)} {...rowProps(selected === key(r), () => setSelected(key(r)))}>
                    <td>
                      <span className={`rank${r.risk_rank <= 3 ? " rank-top" : ""}`}>
                        {r.risk_rank}
                      </span>
                    </td>
                    <td>
                      <span className="cell-title">{product(r.product_id) ?? r.product_id}</span>
                      <span className="cell-sub">
                        {warehouse(r.warehouse_id) ?? r.warehouse_id}
                      </span>
                    </td>
                    <td>
                      <RiskBar value={r.risk_score} />
                    </td>
                    <td className="hide-sm">
                      <AgentVerdict type="risk_score" id={key(r)} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Status>
      <Drawer
        open={Boolean(shown)}
        kicker={shown && `Risk rank #${shown.risk_rank}`}
        title={shown ? (product(shown.product_id) ?? shown.product_id) : ""}
        subtitle={shown && (warehouse(shown.warehouse_id) ?? shown.warehouse_id)}
        onClose={() => setSelected(null)}
      >
        {shown && (
          <>
            <div className="drawer-figure">
              <span className="drawer-figure-value risk">{formatPercent(shown.risk_score)}</span>
              <span className="drawer-figure-label">chance of losing 3+ units in 30 days</span>
              <RiskBar value={shown.risk_score} bare />
            </div>
            <Facts
              items={[
                ["Rank", `#${shown.risk_rank}`],
                ["Product id", shown.product_id],
                ["Warehouse id", shown.warehouse_id],
                ["Scored on", shown.snapshot_date],
                ["Risk model", shown.model_version && `version ${shown.model_version}`],
              ]}
            />
            <DrawerSection title="What the agent found">
              <AgentResult type="risk_score" id={key(shown)} />
            </DrawerSection>
          </>
        )}
      </Drawer>
    </>
  );
}

// A risk score as a short bar with its percentage; `bare` leaves the number out.
export function RiskBar({ value, bare = false }) {
  return (
    <div className="bar" title={formatPercent(value)}>
      <span className="bar-track">
        <span className="bar-fill" style={{ width: formatPercent(value) }} />
      </span>
      {!bare && <span>{formatPercent(value)}</span>}
    </div>
  );
}
