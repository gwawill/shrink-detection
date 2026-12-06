// A titled box that also shows "loading" and error states, so every section behaves the same.
// Since E2 it can carry a link at the right of its header, such as "View all" on the overview.
// Since F3 a panel may have no title, when the page's own title already names it.
export default function Panel({
  title,
  subtitle,
  loading,
  error,
  action,
  className,
  shape,
  children,
}) {
  return (
    <section className={`panel${className ? ` ${className}` : ""}`}>
      {(title || action) && (
        <header className="panel-header">
          <div className="panel-heading">
            {title && <h2>{title}</h2>}
            {subtitle && <p className="muted">{subtitle}</p>}
          </div>
          {action}
        </header>
      )}
      <Status loading={loading} error={error} shape={shape}>
        {children}
      </Status>
    </section>
  );
}

// "View all →": a quiet link to the page with the full list.
export function PanelLink({ href, children }) {
  return (
    <a className="panel-link" href={href}>
      {children}
      <span aria-hidden="true">→</span>
    </a>
  );
}

// Shows an error, or a shimmering placeholder while loading, or else the content.
export function Status({ loading, error, shape, children }) {
  if (error) return <p className="error">Could not load: {error}</p>;
  if (loading) return <Skeleton shape={shape} />;
  return children;
}

// G2: placeholders shaped like what is coming (a chart, a list, a table), at about its
// height, so the page does not jump when the data arrives. The sizes are fixed lists rather
// than random, so the placeholder looks the same on every load.
const BAR_HEIGHTS = [28, 44, 36, 62, 30, 52, 40, 78, 34, 48, 58, 38, 70, 42, 54, 32, 66, 46];
const ROW_WIDTHS = [92, 74, 61, 48, 33];

export function Skeleton({ shape = "lines" }) {
  return (
    <div className={`sk sk-${shape}`} role="status" aria-label="Loading">
      {shape === "chart" &&
        BAR_HEIGHTS.map((height, i) => (
          <span key={i} className="sk-block" style={{ height: `${height}%` }} />
        ))}
      {shape === "hbars" &&
        ROW_WIDTHS.map((width, i) => (
          <span key={i} className="sk-row">
            <span className="sk-line" style={{ width: 64 }} />
            <span className="sk-block" style={{ width: `${width}%` }} />
          </span>
        ))}
      {shape === "feed" &&
        ROW_WIDTHS.map((width, i) => (
          <span key={i} className="sk-row">
            <span className="sk-dot" />
            <span className="sk-stack">
              <span className="sk-line" style={{ width: `${40 + width / 2}%` }} />
              <span className="sk-line sk-faint" style={{ width: `${30 + width / 3}%` }} />
            </span>
            <span className="sk-pill" />
          </span>
        ))}
      {shape === "table" &&
        Array.from({ length: 8 }, (_, i) => (
          <span key={i} className={`sk-row${i === 0 ? " sk-head" : ""}`}>
            <span className="sk-line" style={{ width: "6%" }} />
            <span className="sk-line" style={{ width: `${22 + ROW_WIDTHS[i % 5] / 4}%` }} />
            <span className="sk-line" style={{ width: "14%" }} />
            <span className="sk-line" style={{ width: "18%" }} />
          </span>
        ))}
      {shape === "cards" &&
        [0, 1, 2].map((i) => (
          <span key={i} className="sk-card">
            <span className="sk-line" style={{ width: "45%" }} />
            <span className="sk-line sk-big" style={{ width: "60%" }} />
            <span className="sk-line sk-faint" style={{ width: "85%" }} />
            <span className="sk-line sk-faint" style={{ width: "70%" }} />
          </span>
        ))}
      {shape === "map" && <span className="sk-block sk-map" />}
      {shape === "donut" && (
        <>
          <span className="sk-ring" />
          {ROW_WIDTHS.slice(0, 4).map((width) => (
            <span key={width} className="sk-line" style={{ width: `${width}%` }} />
          ))}
        </>
      )}
      {shape === "lines" &&
        [100, 82, 64].map((width) => (
          <span key={width} className="sk-line" style={{ width: `${width}%` }} />
        ))}
    </div>
  );
}
