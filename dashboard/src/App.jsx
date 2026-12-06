import { useEffect, useState } from "react";
import { useApi } from "./api";
import { CaseProvider } from "./cases";
import AgentsTab from "./components/AgentsTab";
import AlertsTable from "./components/AlertsTable";
import AskBox from "./components/AskBox";
import BrandHeader from "./components/BrandHeader";
import FilterBar from "./components/FilterBar";
import MapSection from "./components/MapSection";
import Overview from "./components/Overview";
import PatternFindings from "./components/PatternFindings";
import ProductFindings from "./components/ProductFindings";
import RiskTable from "./components/RiskTable";
import { formatNumber } from "./format";
import { FilterProvider } from "./filter";
import { NamesProvider } from "./names";
import { useTheme } from "./theme";
import Icon from "./icons";

// The whole dashboard (FR-13), laid out as an application since E1: a sidebar with one link
// per page, a slim top bar with the page's title, and the page itself. Only one page is on
// screen at a time. CaseProvider (T33) lets every part show the agents' result for its own
// rows, and NamesProvider (T45) lets every part show names instead of ids. FilterProvider (G1)
// holds the overview's warehouse filter, so it survives a visit to another page.
//
// G3: pages marked `filtered` show the warehouse filter in the top bar. The others (agent
// activity and Ask) cover every warehouse, so it would do nothing there.
//
// The page lives in the address after the "#" (for example "#risks"), so each page has its own
// link, and the browser's back button moves between pages.
const PAGES = [
  {
    id: "overview",
    filtered: true, // G3: the warehouse filter applies here
    group: "Monitor",
    label: "Overview",
    title: "Overview",
    description: "How much stock is lost, how, and where to look first",
    icon: "grid",
    Content: Overview,
  },
  {
    id: "map",
    filtered: true, // G3: the warehouse filter applies here
    group: "Monitor",
    label: "Map",
    title: "Map",
    description: "Pins by highest risk, halos by money lost, orange routes arriving short",
    icon: "map",
    Content: MapSection,
  },
  {
    id: "alerts",
    filtered: true, // G3: the warehouse filter applies here
    group: "Monitor",
    label: "Live alerts",
    title: "Live alerts",
    description: "Short counts and write-offs at products with 80%+ risk, refreshed every 10 s",
    icon: "bell",
    badge: "alerts",
    Content: () => <TablePanel Table={AlertsTable} />,
  },
  {
    id: "risks",
    filtered: true, // G3: the warehouse filter applies here
    group: "Analyse",
    label: "Risks",
    title: "Top risks, next 30 days",
    description: "Each product's chance of losing 3 or more units in the next 30 days",
    icon: "trend",
    Content: () => <TablePanel Table={RiskTable} />,
  },
  {
    id: "patterns",
    filtered: true, // G3: the warehouse filter applies here
    group: "Analyse",
    label: "Patterns",
    title: "How stock is being lost",
    description: "Past losses grouped into patterns, with what the agent found for each",
    icon: "layers",
    Content: PatternFindings,
  },
  {
    id: "losses",
    filtered: true, // G3: the warehouse filter applies here
    group: "Analyse",
    label: "Losses",
    title: "Where stock is lost",
    description: "Products whose counts came up short, biggest loss first",
    icon: "box",
    Content: () => <TablePanel Table={ProductFindings} />,
  },
  {
    id: "agents",
    group: "AI",
    label: "Agent activity",
    title: "Agent activity",
    description: "Every investigation and discovery run, newest first, refreshed every 10 s",
    icon: "spark",
    Content: () => <TablePanel Table={AgentsTab} />,
  },
  {
    id: "ask",
    group: "AI",
    label: "Ask",
    title: "Ask a question",
    description: "Plain-English answers from the incident notes and findings",
    icon: "chat",
    Content: AskBox,
  },
];
const GROUPS = [...new Set(PAGES.map((page) => page.group))];

export default function App() {
  const page = usePage();
  // On narrow screens the sidebar slides in over the page, opened by the menu button.
  const [menuOpen, setMenuOpen] = useState(false);
  const { Content } = page;
  return (
    <NamesProvider>
      <CaseProvider>
        <FilterProvider>
          <div className={`app${menuOpen ? " menu-open" : ""}`}>
            <Sidebar current={page.id} onNavigate={() => setMenuOpen(false)} />
            <button
              type="button"
              className="scrim"
              aria-label="Close the menu"
              tabIndex={menuOpen ? 0 : -1}
              onClick={() => setMenuOpen(false)}
            />
            <div className="main">
              <header className="topbar">
                <button
                  type="button"
                  className="menu-toggle"
                  aria-expanded={menuOpen}
                  aria-controls="sidebar"
                  aria-label={menuOpen ? "Close the menu" : "Open the menu"}
                  onClick={() => setMenuOpen((open) => !open)}
                >
                  <Icon name="menu" />
                </button>
                <div className="topbar-title">
                  <p className="crumb">
                    {page.group}
                    <span aria-hidden="true">/</span>
                  </p>
                  <h1>{page.title}</h1>
                  <p className="page-desc">{page.description}</p>
                </div>
                <div className="topbar-actions">
                  {page.filtered && <FilterBar />}
                  <span className="live" title="Alerts and agent results refresh on their own">
                    <span className="live-dot" aria-hidden="true" />
                    Live
                  </span>
                  <ThemeSwitch />
                </div>
              </header>
              {/* "key" makes React start each page fresh, so a page never shows the last one's
                state for a moment. */}
              <main className="page" key={page.id}>
                <Content />
              </main>
            </div>
          </div>
        </FilterProvider>
      </CaseProvider>
    </NamesProvider>
  );
}

// The page named after the "#" in the address, or the overview. It listens to the browser's
// "hashchange" event, which fires on every link click and on the back and forward buttons.
function usePage() {
  const read = () => PAGES.find((page) => page.id === window.location.hash.slice(1)) ?? PAGES[0];
  const [page, setPage] = useState(read);
  useEffect(() => {
    const change = () => {
      setPage(read());
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  return page;
}

function Sidebar({ current, onNavigate }) {
  // A small count next to "Live alerts", from the same numbers as the overview's cards.
  const { data } = useApi("/summary", 15000);
  const badges = { alerts: data?.alerts };
  return (
    <aside className="sidebar" id="sidebar">
      <BrandHeader />
      <nav className="nav" aria-label="Pages">
        {GROUPS.map((group) => (
          <div className="nav-group" key={group}>
            <p className="nav-group-label">{group}</p>
            {PAGES.filter((page) => page.group === group).map((page) => (
              <a
                key={page.id}
                href={`#${page.id}`}
                className={`nav-link${page.id === current ? " is-active" : ""}`}
                aria-current={page.id === current ? "page" : undefined}
                onClick={onNavigate}
              >
                <Icon name={page.icon} />
                <span>{page.label}</span>
                {page.badge && badges[page.badge] > 0 && (
                  <span className="nav-badge">{formatNumber(badges[page.badge])}</span>
                )}
              </a>
            ))}
          </div>
        ))}
      </nav>
      <p className="sidebar-foot">Proof of concept · all data is generated for testing</p>
    </aside>
  );
}

// A table page: the table in one framed panel that fills the screen (E3).
function TablePanel({ Table }) {
  return (
    <section className="panel table-page">
      <Table />
    </section>
  );
}

// Light, dark, or follow the computer (E4): three small icon buttons in the top bar.
const THEMES = [
  { value: "system", label: "Follow the computer's setting", icon: "monitor" },
  { value: "light", label: "Light", icon: "sun" },
  { value: "dark", label: "Dark", icon: "moon" },
];

function ThemeSwitch() {
  const [choice, setChoice] = useTheme();
  return (
    <div className="segmented theme-switch" role="group" aria-label="Colour theme">
      {THEMES.map((theme) => (
        <button
          key={theme.value}
          type="button"
          className={choice === theme.value ? "is-active" : ""}
          aria-pressed={choice === theme.value}
          aria-label={theme.label}
          title={theme.label}
          onClick={() => setChoice(theme.value)}
        >
          <Icon name={theme.icon} />
        </button>
      ))}
    </div>
  );
}
