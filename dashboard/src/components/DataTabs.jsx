import { useState } from "react";
import AgentsTab from "./AgentsTab";
import AlertsTable from "./AlertsTable";
import CasesTab from "./CasesTab";
import ProductFindings from "./ProductFindings";
import RiskTable from "./RiskTable";

const TABS = [
  { key: "risks", label: "Top risks, next 30 days", Table: RiskTable },
  { key: "alerts", label: "Live alerts", Table: AlertsTable },
  { key: "products", label: "Where stock is lost", Table: ProductFindings },
  { key: "cases", label: "Cases", Table: CasesTab },
  { key: "agents", label: "Agents", Table: AgentsTab },
];

// The tables, and the Agents tab (T27), in one full-width panel, one tab at a time, so each table has the whole
// width and never needs a scrollbar of its own.
export default function DataTabs() {
  const [active, setActive] = useState(TABS[0].key);
  const { Table } = TABS.find((tab) => tab.key === active);

  return (
    <section className="panel">
      <div className="tabs" role="tablist">
        {TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            role="tab"
            aria-selected={tab.key === active}
            className={`tab${tab.key === active ? " tab-active" : ""}`}
            onClick={() => setActive(tab.key)}
          >
            {tab.label}
          </button>
        ))}
      </div>
      <div role="tabpanel">
        <Table />
      </div>
    </section>
  );
}
