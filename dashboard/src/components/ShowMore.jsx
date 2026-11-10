import { useState } from "react";

export const FIRST_ROWS = 10;

// A React "hook" for long tables: the first 10 rows, or all of them after "Show all".
export function useFirstRows(rows) {
  const [all, setAll] = useState(false);
  const list = rows ?? [];
  return { shown: all ? list : list.slice(0, FIRST_ROWS), all, setAll, total: list.length };
}

// The button under a table. It hides itself when there is nothing more to show.
export function ShowMore({ all, setAll, total }) {
  if (total <= FIRST_ROWS) return null;
  return (
    <div className="show-more">
      <button type="button" onClick={() => setAll(!all)}>
        {all ? "Show fewer" : `Show all ${total}`}
      </button>
    </div>
  );
}
