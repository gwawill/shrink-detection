// The warehouse filter (G1), in the top bar since G3 on every page it applies to: the
// overview, the map and the table pages. One choice, read by every panel through useFilter().
import { useFilter } from "../filter";
import { cityName } from "../format";
import { useNames } from "../names";

// "Warehouse: All warehouses". A plain <select> (the browser's own drop-down), because it
// already works with the keyboard, screen readers and phones.
export default function FilterBar() {
  const { warehouse: chosen, setWarehouse } = useFilter();
  const { warehouse, warehouseIds } = useNames();
  const city = (id) => cityName(warehouse(id)) ?? id;
  const options = [...warehouseIds].sort((a, b) => city(a).localeCompare(city(b)));
  return (
    <div className="filter-bar" role="group" aria-label="Filters">
      <label className={`filter${chosen ? " is-set" : ""}`}>
        <span className="filter-label">Warehouse</span>
        <select value={chosen ?? ""} onChange={(event) => setWarehouse(event.target.value)}>
          <option value="">All warehouses</option>
          {/* A remembered choice shows even before the names arrive. */}
          {chosen && !options.includes(chosen) && <option value={chosen}>{chosen}</option>}
          {options.map((id) => (
            <option key={id} value={id}>
              {city(id)}
            </option>
          ))}
        </select>
      </label>
      {chosen && (
        <button
          type="button"
          className="filter-clear"
          aria-label="Clear the warehouse filter"
          onClick={() => setWarehouse(null)}
        >
          Clear
        </button>
      )}
    </div>
  );
}

// G3: what a page says when the chosen warehouse has none of its rows, with a way back to all
// of them. Without a chosen warehouse it shows nothing, so the page's own message applies.
export function NoneAtWarehouse({ noun }) {
  const { warehouse: chosen, setWarehouse } = useFilter();
  const { warehouse } = useNames();
  if (!chosen) return null;
  return (
    <div className="no-matches">
      <p>
        No {noun} at {cityName(warehouse(chosen)) ?? chosen}.
      </p>
      <button type="button" className="agent-more" onClick={() => setWarehouse(null)}>
        Show all warehouses
      </button>
    </div>
  );
}
