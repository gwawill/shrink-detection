// Names next to ids (T45, FR-35): "Nike Pegasus 7 · P070" instead of just "P070".
//
// NamesProvider loads every product's and warehouse's name once from GET /names. Any component
// inside it can call useNames() to get two small helpers. Like CaseProvider, this works through
// a React "context", so the names do not have to be passed down by hand.
import { createContext, useContext, useMemo } from "react";
import { useApi } from "./api";

const NamesContext = createContext({ product: () => null, warehouse: () => null });

export function NamesProvider({ children }) {
  const { data } = useApi("/names");
  const value = useMemo(
    () => ({
      product: (id) => data?.products?.[id]?.name ?? null,
      warehouse: (id) => data?.warehouses?.[id]?.name ?? null,
    }),
    [data],
  );
  return <NamesContext.Provider value={value}>{children}</NamesContext.Provider>;
}

export const useNames = () => useContext(NamesContext);

// A name with its id underneath, in small grey text. Without a name (the names are not
// published yet), just the id, so nothing breaks.
export function Named({ name, id }) {
  if (!name) return <>{id}</>;
  return (
    <span className="named">
      <span>{name}</span>
      <span className="named-id">{id}</span>
    </span>
  );
}

// A warehouse and a product, side by side: "Memphis DC · Pegasus 7", ids underneath.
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
