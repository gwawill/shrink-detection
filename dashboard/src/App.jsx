import { API_URL } from "./api";
import AlertsTable from "./components/AlertsTable";
import AskBox from "./components/AskBox";
import PatternFindings from "./components/PatternFindings";
import ProductFindings from "./components/ProductFindings";
import RiskTable from "./components/RiskTable";
import SummaryCards from "./components/SummaryCards";

// The whole dashboard: headline numbers, then how, where and where-next, live alerts and the
// question box (FR-13).
export default function App() {
  return (
    <main>
      <header className="page-header">
        <div>
          <h1>Shrink Detection</h1>
          <p className="muted">Where stock is lost, how, and where it will be lost next</p>
        </div>
        <p className="muted small">Data from {API_URL}</p>
      </header>
      <SummaryCards />
      <div className="grid">
        <PatternFindings />
        <RiskTable />
        <AlertsTable />
        <ProductFindings />
        <AskBox />
      </div>
    </main>
  );
}
