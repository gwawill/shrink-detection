// A titled box that also shows "loading" and error states, so every section behaves the same.
export default function Panel({ title, subtitle, loading, error, children, wide = false }) {
  return (
    <section className={`panel${wide ? " panel-wide" : ""}`}>
      <header className="panel-header">
        <h2>{title}</h2>
        {subtitle && <p className="muted">{subtitle}</p>}
      </header>
      {error ? (
        <p className="error">Could not load: {error}</p>
      ) : loading ? (
        <div aria-label="Loading">
          <div className="skeleton" />
          <div className="skeleton" />
          <div className="skeleton" />
        </div>
      ) : (
        children
      )}
    </section>
  );
}
