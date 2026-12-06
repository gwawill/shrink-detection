import { useState } from "react";
import { useApi } from "../api";
import { useFilter } from "../filter";
import { NoneAtWarehouse } from "./FilterBar";
import { AgentResult, AgentVerdict } from "../cases";
import { formatAgo, formatDateTime, formatPercent } from "../format";
import { useNames } from "../names";
import Drawer, { DrawerSection, Facts, rowProps } from "./Drawer";
import { Status } from "./Panel";
import { NoMatches, SortHeader, Toolbar, useTable } from "./TableControls";
import { withWarehouse } from "../scope.js";

const REFRESH_MS = 10000;

// What an alert's event was, in a few words. A count's quantity is the number counted; a
// write-off's quantity is negative (units taken off the books).
export function whatHappened(alert) {
  if (alert.event_type === "counted") return `Short count · ${alert.quantity} counted`;
  return `Write-off · ${Math.abs(alert.quantity)} units`;
}

// Live alerts from the stream (T14), newest first, refreshed every 10 seconds. Since D3:
// search by place, filter by kind of event, sort by place, time or risk. Since E3 each alert
// is one line; clicking it opens a side panel with the details and the agent's result (T33).
export default function AlertsTable() {
  const { warehouse: chosen } = useFilter(); // G3: one warehouse, or all
  const { data, error, loading } = useApi(withWarehouse("/alerts?limit=50", chosen), REFRESH_MS);
  const { product, warehouse } = useNames();
  const [selected, setSelected] = useState(null); // the open alert's id
  const table = useTable(data, {
    searchText: (a) =>
      [product(a.product_id), a.product_id, warehouse(a.warehouse_id), a.warehouse_id].join(" "),
    filters: [
      { key: "counted", label: "Short counts", test: (a) => a.event_type === "counted" },
      { key: "adjusted", label: "Write-offs", test: (a) => a.event_type !== "counted" },
    ],
    sorts: {
      where: (a) => `${product(a.product_id) ?? a.product_id}`,
      when: (a) => new Date(a.created_at).getTime(),
      risk: (a) => a.risk_score,
    },
    defaultSort: { key: "when", direction: "desc" },
  });
  const shown = (data ?? []).find((a) => a.alert_id === selected);

  return (
    <>
      <Status loading={loading} error={error} shape="table">
        {table.total === 0 ? (
          chosen ? (
            <NoneAtWarehouse noun="alerts" />
          ) : (
            <p className="muted">No alerts yet. Run the live consumer to score new events.</p>
          )
        ) : (
          <>
            <Toolbar table={table} placeholder="Search products or warehouses" noun="alerts" />
            {table.rows.length === 0 ? (
              <NoMatches table={table} />
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <SortHeader table={table} column="where">
                        Product
                      </SortHeader>
                      <th className="hide-sm">What happened</th>
                      <SortHeader table={table} column="when" className="hide-sm">
                        When
                      </SortHeader>
                      <SortHeader table={table} column="risk" className="right">
                        Risk
                      </SortHeader>
                      <th className="hide-sm">Agent</th>
                    </tr>
                  </thead>
                  <tbody>
                    {table.rows.map((a) => (
                      <tr
                        key={a.alert_id}
                        {...rowProps(selected === a.alert_id, () => setSelected(a.alert_id))}
                      >
                        <td>
                          <span className="cell-title">
                            {product(a.product_id) ?? a.product_id}
                          </span>
                          <span className="cell-sub">
                            {warehouse(a.warehouse_id) ?? a.warehouse_id}
                          </span>
                        </td>
                        <td className="nowrap hide-sm">{whatHappened(a)}</td>
                        <td
                          className="nowrap muted-cell hide-sm"
                          title={formatDateTime(a.created_at)}
                        >
                          {formatAgo(a.created_at)}
                        </td>
                        <td className="right">
                          <span className="risk-pill">{formatPercent(a.risk_score)}</span>
                        </td>
                        <td className="hide-sm">
                          <AgentVerdict type="alert" id={String(a.alert_id)} />
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </Status>
      <Drawer
        open={Boolean(shown)}
        kicker={shown && `Live alert #${shown.alert_id}`}
        title={shown ? (product(shown.product_id) ?? shown.product_id) : ""}
        subtitle={shown && (warehouse(shown.warehouse_id) ?? shown.warehouse_id)}
        onClose={() => setSelected(null)}
      >
        {shown && (
          <>
            <div className="drawer-figure">
              <span className="drawer-figure-value">{whatHappened(shown)}</span>
              <span className="drawer-figure-label">
                Risk {formatPercent(shown.risk_score)} when it happened
              </span>
            </div>
            <Facts
              items={[
                ["Event time", formatDateTime(shown.event_time)],
                ["Alert raised", formatDateTime(shown.created_at)],
                ["Event id", shown.event_id],
                ["Product id", shown.product_id],
                ["Warehouse id", shown.warehouse_id],
                ["Risk model", shown.model_version && `version ${shown.model_version}`],
              ]}
            />
            <DrawerSection title="What the agent found">
              <AgentResult type="alert" id={String(shown.alert_id)} />
            </DrawerSection>
          </>
        )}
      </Drawer>
    </>
  );
}
