// A titled box that also shows "loading" and error states, so every section behaves the same.
export default function Panel({ title, subtitle, loading, error, children }) {
  return (
    <section className="panel">
      <header className="panel-header">
        <h2>{title}</h2>
        {subtitle && <p className="muted">{subtitle}</p>}
      </header>
      <Status loading={loading} error={error}>
        {children}
      </Status>
    </section>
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
