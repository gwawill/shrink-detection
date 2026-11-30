import { API_URL } from "./api";
import { CaseProvider } from "./cases";
import AskBox from "./components/AskBox";
import BrandHeader from "./components/BrandHeader";
import DataTabs from "./components/DataTabs";
import PatternFindings from "./components/PatternFindings";
import SummaryCards from "./components/SummaryCards";
import { NamesProvider } from "./names";

// The whole dashboard (FR-13): headline numbers, the question box near the top (it is what
// people use most), the loss patterns, then one tabbed panel with the three tables: where
// next, live alerts and where stock was lost. CaseProvider (T33) lets every part show the
// agents' result for its own rows. NamesProvider (T45) lets every part show product and
// warehouse names next to their ids.
export default function App() {
  return (
    <NamesProvider>
      <CaseProvider>
        <header className="topbar">
          <div className="topbar-inner">
            <BrandHeader />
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
    </NamesProvider>
  );
}
