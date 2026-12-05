// The side panel the data pages open when a row is clicked (E3). It slides in from the right
// over the page and shows everything about that row: its details, and what the agent found.
//
// It does not dim the page, so the table stays readable and another row can be clicked
// straight away; the panel then shows that row instead. Escape or the × closes it.
import { useEffect, useRef } from "react";

export default function Drawer({ open, kicker, title, subtitle, onClose, children }) {
  const panel = useRef(null);

  // Escape closes the panel. The listener is only there while the panel is open.
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (event) => event.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  // Move the keyboard focus into the panel when it opens, so the next Tab stays inside it.
  // While it is open, a class on <body> lets wide screens make room for it (styles.css), so
  // the panel never hides the table's last columns.
  useEffect(() => {
    if (!open) return undefined;
    panel.current?.focus();
    document.body.classList.add("has-drawer");
    return () => document.body.classList.remove("has-drawer");
  }, [open]);

  if (!open) return null;
  return (
    <aside className="drawer" role="dialog" aria-label={title} tabIndex={-1} ref={panel}>
      <header className="drawer-head">
        <div className="drawer-heading">
          {kicker && <p className="drawer-kicker">{kicker}</p>}
          <h2>{title}</h2>
          {subtitle && <p className="drawer-sub">{subtitle}</p>}
        </div>
        <button type="button" className="drawer-close" onClick={onClose} aria-label="Close">
          ×
        </button>
      </header>
      <div className="drawer-body">{children}</div>
    </aside>
  );
}

// A section inside the panel, with a small uppercase heading.
export function DrawerSection({ title, children }) {
  return (
    <section className="drawer-section">
      <h3>{title}</h3>
      {children}
    </section>
  );
}

// Facts as label/value pairs in a two-column grid: [["Rank", "#1"], ["Model", "v35"]].
export function Facts({ items }) {
  return (
    <dl className="facts">
      {items
        .filter(([, value]) => value != null && value !== "")
        .map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
    </dl>
  );
}

// Makes a table row act like a button: click, Enter or Space selects it. Returns the props to
// spread on the <tr>.
export function rowProps(selected, onSelect) {
  return {
    className: `clickable${selected ? " is-selected" : ""}`,
    tabIndex: 0,
    "aria-selected": selected,
    onClick: onSelect,
    onKeyDown: (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        onSelect();
      }
    },
  };
}
