// The overview's warehouse filter (G1): one choice, "all warehouses" or one of them, that every
// overview panel reads. It works through a React "context" (like the names and the case files),
// so no panel needs it passed down by hand.
//
// The choice is kept in sessionStorage (the browser's storage for this tab), so moving to
// another page and back, or reloading, keeps it. Closing the tab forgets it.
import { createContext, useCallback, useContext, useState } from "react";

const KEY = "filter:warehouse";
const FilterContext = createContext({ warehouse: null, setWarehouse: () => {} });

function stored() {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null; // storage blocked: start with all warehouses
  }
}

export function FilterProvider({ children }) {
  const [warehouse, setState] = useState(stored);
  const setWarehouse = useCallback((id) => {
    setState(id || null);
    try {
      if (id) sessionStorage.setItem(KEY, id);
      else sessionStorage.removeItem(KEY);
    } catch {
      // Storage blocked: the choice still holds until the page reloads.
    }
  }, []);
  return (
    <FilterContext.Provider value={{ warehouse, setWarehouse }}>{children}</FilterContext.Provider>
  );
}

export const useFilter = () => useContext(FilterContext);
