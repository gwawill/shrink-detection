import { useState } from "react";
import { useApi } from "../api";
import { useFilter } from "../filter";
import { NoneAtWarehouse } from "./FilterBar";
import { AgentResult, AgentVerdict } from "../cases";
import { formatMoney, formatNumber, patternLabel, patternShort } from "../format";
import { useNames, useNameText } from "../names";
import Drawer, { DrawerSection, Facts, rowProps } from "./Drawer";
import { Status } from "./Panel";
import { PatternChip } from "./RunDetail";
import { NoMatches, SortHeader, Toolbar, useTable } from "./TableControls";
import { withWarehouse } from "../scope.js";

// Where stock is lost: the products whose counts keep coming up short (T09), with the pattern
// that explains each one (T10). Since D3: search by place, one filter chip per pattern, and
// sorting by product or money. Since E3 each product is one line; clicking it opens a side
// panel with the details and the agent's result or an Investigate button (T35).
export default function ProductFindings() {
  const { warehouse: chosen } = useFilter(); // G3: one warehouse, or all
  const { data, error, loading } = useApi(
    withWarehouse("/findings?level=product&limit=100", chosen),
  );
  const { product, warehouse } = useNames();
  const nameText = useNameText();
  const [selected, setSelected] = useState(null); // the open finding's id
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
      where: (f) => product(f.product_id) ?? f.product_id,
      counts: (f) => f.events,
      units: (f) => f.units,
      value: (f) => f.value,
    },
    defaultSort: { key: "value", direction: "desc" },
  });
  const shown = (data ?? []).find((f) => f.finding_id === selected);

  return (
    <>
      <Status loading={loading} error={error} shape="table">
        <Toolbar
          table={table}
          placeholder="Search products, warehouses or patterns"
          noun="products"
        />
        {table.rows.length === 0 ? (
          table.total === 0 && chosen ? (
            <NoneAtWarehouse noun="short products" />
          ) : (
            <NoMatches table={table} />
          )
        ) : (
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <SortHeader table={table} column="where">
                    Product
                  </SortHeader>
                  <th className="hide-sm">Pattern</th>
                  <SortHeader table={table} column="counts" className="right hide-sm">
                    Short counts
                  </SortHeader>
                  <SortHeader table={table} column="units" className="right hide-sm">
                    Units
                  </SortHeader>
                  <SortHeader table={table} column="value" className="right">
                    Lost
                  </SortHeader>
                  <th className="hide-sm">Agent</th>
                </tr>
              </thead>
              <tbody>
                {table.rows.map((f) => (
                  <tr
                    key={f.finding_id}
                    {...rowProps(selected === f.finding_id, () => setSelected(f.finding_id))}
                  >
                    <td>
                      <span className="cell-title">{product(f.product_id) ?? f.product_id}</span>
                      <span className="cell-sub">
                        {warehouse(f.warehouse_id) ?? f.warehouse_id}
                      </span>
                    </td>
                    <td className="hide-sm">
                      <PatternChip pattern={f.pattern} />
                    </td>
                    <td className="right num hide-sm">{formatNumber(f.events)}</td>
                    <td className="right num hide-sm">{formatNumber(f.units)}</td>
                    <td className="right num strong">{formatMoney(f.value)}</td>
                    <td className="hide-sm">
                      <AgentVerdict type="finding" id={f.finding_id} />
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
        kicker={shown && patternLabel(shown.pattern)}
        title={shown ? (product(shown.product_id) ?? shown.product_id) : ""}
        subtitle={shown && (warehouse(shown.warehouse_id) ?? shown.warehouse_id)}
        onClose={() => setSelected(null)}
      >
        {shown && (
          <>
            <div className="drawer-figure">
              <span className="drawer-figure-value">{formatMoney(shown.value)}</span>
              <span className="drawer-figure-label">
                lost in {formatNumber(shown.events)} short counts, {formatNumber(shown.units)} units
              </span>
            </div>
            <Facts
              items={[
                ["Pattern", <PatternChip key="p" pattern={shown.pattern} />],
                ["First short", shown.first_date],
                ["Last short", shown.last_date],
                ["Finding id", shown.finding_id],
                ["Product id", shown.product_id],
                ["Warehouse id", shown.warehouse_id],
              ]}
            />
            {shown.evidence && (
              <DrawerSection title="What detection saw">
                <p className="drawer-text">{nameText(shown.evidence)}</p>
              </DrawerSection>
            )}
            <DrawerSection title="What the agent found">
              <AgentResult type="finding" id={shown.finding_id} />
            </DrawerSection>
          </>
        )}
      </Drawer>
    </>
  );
}
