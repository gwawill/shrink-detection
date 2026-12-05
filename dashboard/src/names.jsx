// Names instead of ids (T45, T46, FR-35): "Nike Pegasus 7" instead of "P070".
//
// NamesProvider loads every product's and warehouse's name once from GET /names. Any component
// inside it can call useNames() to get two small helpers. Like CaseProvider, this works through
// a React "context", so the names do not have to be passed down by hand.
import { createContext, useCallback, useContext, useMemo } from "react";
import { useApi } from "./api";

const NamesContext = createContext({
  product: () => null,
  warehouse: () => null,
  warehouseIds: [],
  toId: [],
});

export function NamesProvider({ children }) {
  const { data } = useApi("/names");
  const value = useMemo(() => {
    const products = displayNames(data?.products ?? {});
    const warehouses = Object.fromEntries(
      Object.entries(data?.warehouses ?? {}).map(([id, w]) => [id, w.name]),
    );
    // Name -> id, longest names first, so the question box can turn names back into ids.
    const toId = [...Object.entries(products), ...Object.entries(warehouses)]
      .map(([id, name]) => [name, id])
      .sort((a, b) => b[0].length - a[0].length);
    return {
      product: (id) => products[id] ?? null,
      warehouse: (id) => warehouses[id] ?? null,
      warehouseIds: Object.keys(warehouses), // G1: the choices in the warehouse filter
      toId,
    };
  }, [data]);
  return <NamesContext.Provider value={value}>{children}</NamesContext.Provider>;
}

// Each product's name as shown. Some products share a name (the same line and number), so
// those also show their style code, the code retailers use to tell products apart:
// "Nike Air Max 90 6 (PB3960-100)". A name no other product has is shown on its own (T46).
function displayNames(products) {
  const count = {};
  for (const p of Object.values(products)) count[p.name] = (count[p.name] ?? 0) + 1;
  return Object.fromEntries(
    Object.entries(products).map(([id, p]) => [
      id,
      count[p.name] > 1 && p.style_code ? `${p.name} (${p.style_code})` : p.name,
    ]),
  );
}

// T46: the question box shows names, but the answer step finds places by their ids. This
// turns every known name in a question back into its id before it is sent.
export function useIdText() {
  const { toId } = useNames();
  return useCallback(
    (text) => toId.reduce((result, [name, id]) => result.split(name).join(id), text),
    [toId],
  );
}

export const useNames = () => useContext(NamesContext);

// A whole warehouse id (W3) or product id (P057), and nothing that merely contains one: the
// lookarounds skip dock ids ("W3-D1"), finding ids ("P-W5-P057") and employee ids ("EMP057"),
// because a dash or letter touches them.
const ID_IN_TEXT = /(?<![-\w])(W\d{1,2}|P\d{3})(?![-\w])/g;

// T46: a function that swaps every whole id in a sentence for its name, so texts written by
// detection, the agents and the question box read "Nike Reno Distribution Center" instead of
// "W3". Ids without a published name stay as they are.
export function useNameText() {
  const { product, warehouse } = useNames();
  return useCallback(
    (text) =>
      typeof text === "string"
        ? text.replace(ID_IN_TEXT, (id) => (id[0] === "W" ? warehouse(id) : product(id)) ?? id)
        : text,
    [product, warehouse],
  );
}

// A name on its own; the id shows as a tooltip when the mouse rests on it (T46). Without a
// name (the names are not published yet), just the id, so nothing breaks.
export function Named({ name, id }) {
  if (!name) return <>{id}</>;
  return (
    <span className="named" title={id}>
      {name}
    </span>
  );
}

// A warehouse and a product, side by side: "Nike Reno Distribution Center · Nike Pegasus 7".
export function Place({ warehouseId, productId }) {
  const { product, warehouse } = useNames();
  return (
    <span className="place-pair">
      <Named name={warehouse(warehouseId)} id={warehouseId} />
      {productId && (
        <>
          <span className="place-sep" aria-hidden="true">
            ·
          </span>
          <Named name={product(productId)} id={productId} />
        </>
      )}
    </span>
  );
}
