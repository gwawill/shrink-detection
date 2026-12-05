// A titled box that also shows "loading" and error states, so every section behaves the same.
// Since E2 it can carry a link at the right of its header, such as "View all" on the overview.
// Since F3 a panel may have no title, when the page's own title already names it.
export default function Panel({ title, subtitle, loading, error, action, className, children }) {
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
      <Status loading={loading} error={error}>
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

// Shows an error, or shimmering placeholder bars while loading, or else the content.
export function Status({ loading, error, children }) {
  if (error) return <p className="error">Could not load: {error}</p>;
  if (loading)
    return (
      <div aria-label="Loading">
        <div className="skeleton" />
        <div className="skeleton" />
        <div className="skeleton" />
      </div>
    );
  return children;
}
