import { API_URL } from "./api";
import { CaseProvider } from "./cases";
import AskBox from "./components/AskBox";
import DataTabs from "./components/DataTabs";
import PatternFindings from "./components/PatternFindings";
import SummaryCards from "./components/SummaryCards";

// The whole dashboard (FR-13): headline numbers, the question box near the top (it is what
// people use most), the loss patterns, then one tabbed panel with the three tables: where
// next, live alerts and where stock was lost. CaseProvider (T33) lets every part show the
// agents' result for its own rows.
export default function App() {
  return (
    <CaseProvider>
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
        <div className="stack">
          <AskBox />
          <PatternFindings />
          <DataTabs />
        </div>
      </main>
    </CaseProvider>
  );
}
