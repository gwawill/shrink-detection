// Search, filter chips and sorting for the tables (D3). One shared set of controls, so all four
// tabs behave the same way. Everything happens in the browser on the rows already loaded: no
// API call changes.
//
// - useTable(rows, options): applies the search text, the chosen filter and the sort order,
//   and returns the rows to show plus everything the controls need.
// - <Toolbar>: the search box, the filter chips (each with its count), and "Showing 8 of 25".
// - <SortHeader>: a column header you click to sort by it; click again to reverse.
import { useMemo, useState } from "react";

// options:
//   searchText(row) -> the text the search box looks in (names, ids, patterns...)
//   filters: [{ key, label, test(row) }]  one-click filters; "All" is added automatically
//   sorts: { key: (row) -> value }        what each sortable column sorts by
//   defaultSort: { key, direction }       "asc" or "desc"
export function useTable(rows, { searchText, filters = [], sorts = {}, defaultSort }) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [sort, setSort] = useState(defaultSort ?? null);

  const all = useMemo(() => rows ?? [], [rows]);

  // Rows matching the search; the filter counts are taken from these, so a chip's count always
  // says how many rows clicking it would show.
  const searched = useMemo(() => {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (words.length === 0) return all;
    return all.filter((row) => {
      const text = (searchText?.(row) ?? "").toLowerCase();
      return words.every((word) => text.includes(word));
    });
  }, [all, query, searchText]);

  const counts = useMemo(
    () => Object.fromEntries(filters.map((f) => [f.key, searched.filter(f.test).length])),
    [filters, searched],
  );

  const visible = useMemo(() => {
    const chosen = filters.find((f) => f.key === filter);
    const filtered = chosen ? searched.filter(chosen.test) : searched;
    if (!sort || !sorts[sort.key]) return filtered;
    const value = sorts[sort.key];
    const sign = sort.direction === "asc" ? 1 : -1;
    return [...filtered].sort((a, b) => {
      const x = value(a);
      const y = value(b);
      if (x == null && y == null) return 0;
      if (x == null) return 1; // empty values always last
      if (y == null) return -1;
      return (typeof x === "string" ? x.localeCompare(y) : x - y) * sign;
    });
  }, [filters, filter, searched, sort, sorts]);

  function toggleSort(key) {
    setSort((current) =>
      current?.key === key
        ? { key, direction: current.direction === "asc" ? "desc" : "asc" }
        : { key, direction: key === defaultSort?.key ? defaultSort.direction : "desc" },
    );
  }

  function clear() {
    setQuery("");
    setFilter("all");
  }

  return {
    rows: visible,
    total: all.length,
    query,
    setQuery,
    filter,
    setFilter,
    filters,
    counts,
    sort,
    toggleSort,
    clear,
    filtered: query.trim() !== "" || filter !== "all",
  };
}

export function Toolbar({ table, placeholder = "Search", noun = "rows" }) {
  return (
    <div className="table-toolbar">
      <label className="table-search">
        <svg viewBox="0 0 16 16" aria-hidden="true">
          <circle cx="7" cy="7" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.5" />
          <path d="m10.5 10.5 3 3" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
        </svg>
        <input
          type="search"
          value={table.query}
          onChange={(event) => table.setQuery(event.target.value)}
          placeholder={placeholder}
          aria-label={placeholder}
        />
        {table.query && (
          <button
            type="button"
            className="table-search-clear"
            onClick={() => table.setQuery("")}
            aria-label="Clear the search"
          >
            ×
          </button>
        )}
      </label>
      {table.filters.length > 0 && (
        <div className="filter-chips" role="group" aria-label="Filter">
          <FilterChip table={table} value="all" label="All" count={null} />
          {table.filters.map((f) => (
            <FilterChip
              key={f.key}
              table={table}
              value={f.key}
              label={f.label}
              count={table.counts[f.key]}
              pattern={f.pattern}
            />
          ))}
        </div>
      )}
      <span className="table-count" aria-live="polite">
        {table.filtered
          ? `${table.rows.length} of ${table.total} ${noun}`
          : `${table.total} ${noun}`}
      </span>
    </div>
  );
}

function FilterChip({ table, value, label, count, pattern }) {
  const active = table.filter === value;
  return (
    <button
      type="button"
      className={`filter-chip${active ? " is-active" : ""}`}
      aria-pressed={active}
      data-pattern={pattern}
      disabled={count === 0 && !active}
      onClick={() => table.setFilter(active && value !== "all" ? "all" : value)}
    >
      {pattern && <span className="filter-dot" aria-hidden="true" />}
      {label}
      {count != null && <span className="filter-count">{count}</span>}
    </button>
  );
}

// A sortable column header. aria-sort tells screen readers the current order.
export function SortHeader({ table, column, children, className }) {
  const active = table.sort?.key === column;
  const direction = active ? table.sort.direction : null;
  return (
    <th
      className={className}
      aria-sort={active ? (direction === "asc" ? "ascending" : "descending") : "none"}
    >
      <button
        type="button"
        className={`sort-button${active ? " is-active" : ""}`}
        onClick={() => table.toggleSort(column)}
      >
        {children}
        <span className="sort-arrow" aria-hidden="true">
          {direction === "asc" ? "↑" : direction === "desc" ? "↓" : "↕"}
        </span>
      </button>
    </th>
  );
}

// When nothing matches: a friendly line and a way out.
export function NoMatches({ table }) {
  return (
    <div className="no-matches">
      <p>Nothing matches {table.query ? `“${table.query}”` : "this filter"}.</p>
      <button type="button" className="agent-more" onClick={table.clear}>
        Clear filters
      </button>
    </div>
  );
}
