import { useEffect, useState } from "react";
import AgentsTab from "./AgentsTab";
import AlertsTable from "./AlertsTable";
import ProductFindings from "./ProductFindings";
import RiskTable from "./RiskTable";

const TABS = [
  { key: "risks", label: "Top risks, next 30 days", Table: RiskTable },
  { key: "alerts", label: "Live alerts", Table: AlertsTable },
  { key: "products", label: "Where stock is lost", Table: ProductFindings },
  { key: "agents", label: "Agent activity", Table: AgentsTab },
];

// The tables, and the Agent activity tab (T27), in one full-width panel, one tab at a time, so
// each table has the whole width and never needs a scrollbar of its own.
export default function DataTabs() {
  const [active, setActive] = useState(TABS[0].key);
  const { Table } = TABS.find((tab) => tab.key === active);

  // D2: a link to "#risks" or "#alerts" (from the headline cards) opens that tab and scrolls to
  // this section. The browser announces each change of "#..." with a "hashchange" event.
  useEffect(() => {
    const open = () => {
      const key = window.location.hash.slice(1);
      if (!TABS.some((tab) => tab.key === key)) return;
      setActive(key);
      document.getElementById("details")?.scrollIntoView({ behavior: "smooth" });
    };
    open();
    window.addEventListener("hashchange", open);
    return () => window.removeEventListener("hashchange", open);
  }, []);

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
