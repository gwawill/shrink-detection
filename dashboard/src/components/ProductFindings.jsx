import { Fragment } from "react";
import { useApi } from "../api";
import { AgentResult } from "../cases";
import { formatMoney, formatNumber, patternLabel, patternShort } from "../format";
import { Place, useNames } from "../names";
import { Status } from "./Panel";
import { ShowMore, useFirstRows } from "./ShowMore";
import { NoMatches, SortHeader, Toolbar, useTable } from "./TableControls";

// Where stock is lost: the products whose counts keep coming up short (T09), with the pattern
// that explains each one (T10), and the agent's result or an Investigate button (T35). On its
// own page since E1. Since T50 each row has two parts: where (with the pattern and the details
// underneath) and the money lost. Since D3: search by place, one filter chip per pattern, and
// sorting by place or money.
export default function ProductFindings() {
  const { data, error, loading } = useApi("/findings?level=product&limit=25");
  const { product, warehouse } = useNames();
  // One chip per pattern that appears in the data, in the order it first appears.
  const patterns = [...new Set((data ?? []).map((f) => f.pattern))];
  const table = useTable(data, {
    searchText: (f) =>
      [
        product(f.product_id),
        f.product_id,
        warehouse(f.warehouse_id),
        f.warehouse_id,
        patternLabel(f.pattern),
      ].join(" "),
    filters: patterns.map((pattern) => ({
      key: pattern,
      label: patternShort(pattern),
      pattern,
      test: (f) => f.pattern === pattern,
    })),
    sorts: {
      where: (f) => `${warehouse(f.warehouse_id) ?? f.warehouse_id} ${product(f.product_id) ?? ""}`,
      value: (f) => f.value,
    },
    defaultSort: { key: "value", direction: "desc" },
  });
  const rows = useFirstRows(table.rows);
  return (
    <>
      <p className="tab-intro">
        Past losses: products whose stock counts came up short, with the pattern that explains each
        one, biggest loss first.
      </p>
      <Status loading={loading} error={error}>
        <Toolbar
          table={table}
          placeholder="Search products, warehouses or patterns"
          noun="products"
        />
        {table.rows.length === 0 ? (
          <NoMatches table={table} />
        ) : (
          <table className="result-list">
            <thead>
              <tr>
                <SortHeader table={table} column="where">
                  Where
                </SortHeader>
                <SortHeader table={table} column="value" className="right">
                  Lost
                </SortHeader>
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
                      <span className="row-meta">
                        <span className="chip" data-pattern={f.pattern}>
                          {patternLabel(f.pattern)}
                        </span>
                        <span>
                          {formatNumber(f.events)} short counts · {formatNumber(f.units)} units ·{" "}
                          {f.first_date} → {f.last_date}
                        </span>
                      </span>
                    </td>
                    <td className="right">
                      <span className="row-value">{formatMoney(f.value)}</span>
                    </td>
                  </tr>
                  <tr className="agent-row">
                    <td colSpan={2}>
                      <AgentResult type="finding" id={f.finding_id} />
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
