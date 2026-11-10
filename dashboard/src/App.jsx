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
    <>
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <div className="brand-mark" aria-hidden="true">
              SD
            </div>
            <div>
              <h1>Shrink Detection</h1>
              <p>Where stock is lost, how, and where it will be lost next</p>
            </div>
          </div>
          <div className="topbar-meta">
            <span className="muted small">Data from {API_URL}</span>
            <span className="live">
              <span className="live-dot" aria-hidden="true" />
              Live
            </span>
          </div>
        </div>
      </header>
      <main>
        <SummaryCards />
        <div className="grid">
          <PatternFindings />
          <RiskTable />
          <AlertsTable />
          <ProductFindings />
          <AskBox />
        </div>
      </main>
    </>
  );
}
