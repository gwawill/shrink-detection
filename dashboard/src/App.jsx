import { useEffect, useState } from "react";
import { CaseProvider } from "./cases";
import AskBox from "./components/AskBox";
import BrandHeader, { useBrand } from "./components/BrandHeader";
import DataTabs from "./components/DataTabs";
import MapSection from "./components/MapSection";
import PatternFindings from "./components/PatternFindings";
import SummaryCards from "./components/SummaryCards";
import { NamesProvider } from "./names";

// The menu in the header. Each link jumps to its section further down the page (T47).
const SECTIONS = [
  { id: "overview", label: "Overview" },
  { id: "map", label: "Map" },
  { id: "ask", label: "Ask" },
  { id: "patterns", label: "Patterns" },
  { id: "details", label: "Risks & alerts" },
];

// The whole dashboard (FR-13). Since T47 it is laid out like a big brand's website: a header
// with a menu, a full-width "hero" banner with the headline numbers, then full-width sections
// (question box, loss patterns, the tabbed tables), and a footer. The "athletic" brand style
// in styles.css gives it the bold black-and-white look; the default style keeps the original
// look with the same layout. CaseProvider (T33) lets every part show the agents' result for its
// own rows, and NamesProvider (T45) lets every part show names instead of ids.
export default function App() {
  const scrolled = useScrolled();
  // D6: on narrow screens the section links live in a menu opened by a button.
  const [menuOpen, setMenuOpen] = useState(false);
  return (
    <NamesProvider>
      <CaseProvider>
        {/* "is-solid" once the page is scrolled: the clear header over the dark banner becomes
            a frosted bar. "menu-open" while the phone menu is showing. */}
        <header
          className={`topbar${scrolled || menuOpen ? " is-solid" : ""}${menuOpen ? " menu-open" : ""}`}
        >
          <div className="topbar-inner">
            <BrandHeader />
            <nav className="topnav" id="section-menu" aria-label="Sections">
              {SECTIONS.map((section) => (
                <a key={section.id} href={`#${section.id}`} onClick={() => setMenuOpen(false)}>
                  {section.label}
                </a>
              ))}
            </nav>
            <div className="topbar-meta">
              <span className="live">
                <span className="live-dot" aria-hidden="true" />
                Live
              </span>
              <button
                type="button"
                className="menu-toggle"
                aria-expanded={menuOpen}
                aria-controls="section-menu"
                aria-label={menuOpen ? "Close the menu" : "Open the menu"}
                onClick={() => setMenuOpen((open) => !open)}
              >
                <span aria-hidden="true" />
              </button>
            </div>
          </div>
        </header>
        <main>
          <Hero />
          <section id="map" className="band band-alt">
            <div className="container">
              <MapSection />
            </div>
          </section>
          <section id="ask" className="band">
            <div className="container">
              <AskBox />
            </div>
          </section>
          <section id="patterns" className="band band-alt">
            <div className="container">
              <PatternFindings />
            </div>
          </section>
          <section id="details" className="band">
            <div className="container">
              <DataTabs />
            </div>
          </section>
        </main>
        <Footer />
      </CaseProvider>
    </NamesProvider>
  );
}

// True once the page has scrolled down a little (T47). It listens to the browser's "scroll"
// event, and removes the listener again when the page goes away.
function useScrolled(threshold = 40) {
  const [scrolled, setScrolled] = useState(false);
  useEffect(() => {
    const check = () => setScrolled(window.scrollY > threshold);
    check();
    window.addEventListener("scroll", check, { passive: true });
    return () => window.removeEventListener("scroll", check);
  }, [threshold]);
  return scrolled;
}

// The banner at the top: a big headline and the four headline numbers.
function Hero() {
  const brand = useBrand();
  return (
    <section id="overview" className="hero">
      <div className="container">
        <h2 className="hero-title">Shrink detection</h2>
        <p className="hero-lede">{brand.tagline}</p>
        <SummaryCards />
      </div>
    </section>
  );
}

function Footer() {
  const brand = useBrand();
  return (
    <footer className="site-footer">
      <div className="container footer-inner">
        <div>
          <p className="footer-title">Shrink Detection</p>
          <p>
            A proof of concept for {brand.name}: where stock is lost, how it is lost, and where it
            will be lost next. All data is generated for testing.
          </p>
        </div>
        <nav className="footer-links" aria-label="Sections">
          {SECTIONS.map((section) => (
            <a key={section.id} href={`#${section.id}`}>
              {section.label}
            </a>
          ))}
        </nav>
      </div>
    </footer>
  );
}
