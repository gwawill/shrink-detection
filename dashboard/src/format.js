// Small helpers for showing numbers and names the way people read them.

const money = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

export const formatMoney = (value) => (value == null ? "–" : money.format(value));
export const formatNumber = (value) => (value == null ? "–" : value.toLocaleString("en-US"));
export const formatPercent = (value) => (value == null ? "–" : `${Math.round(value * 100)}%`);

export function formatDateTime(value) {
  if (!value) return "–";
  return new Date(value).toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

// Plain-English names for the detection patterns (T10).
export const PATTERN_LABELS = {
  expensive_products: "Expensive products going missing",
  employee_writeoffs: "One employee's write-offs",
  transfer_mismatch: "Transfers arriving short",
  one_dock: "Short deliveries at one dock",
  unexplained: "Unexplained",
  discovered: "Found by an adopted rule", // T41
};

export const patternLabel = (pattern) => PATTERN_LABELS[pattern] ?? pattern;

// Shorter names for narrow table columns.
export const PATTERN_SHORT = {
  expensive_products: "Expensive items",
  employee_writeoffs: "Write-offs",
  transfer_mismatch: "Transfers",
  one_dock: "One dock",
  unexplained: "Unexplained",
  discovered: "Adopted rule",
};

export const patternShort = (pattern) => PATTERN_SHORT[pattern] ?? pattern;

// Where a finding is, in one short phrase. With `names` (from useNames, T45), warehouses and
// products are shown by name, such as "Memphis Distribution Center · dock W1-D2".
export function findingPlace(finding, names = null) {
  const wh = (id) => names?.warehouse(id) ?? id;
  const pr = (id) => names?.product(id) ?? id;
  if (finding.level === "rule") return finding.rules; // T41: "rule 2: Returns without sales"
  if (finding.employee_id) return `${wh(finding.warehouse_id)} · employee ${finding.employee_id}`;
  if (finding.dock_id) return `${wh(finding.warehouse_id)} · dock ${finding.dock_id}`;
  if (finding.to_warehouse_id) {
    return `${wh(finding.warehouse_id)} → ${wh(finding.to_warehouse_id)}`;
  }
  if (finding.product_id) return `${wh(finding.warehouse_id)} · ${pr(finding.product_id)}`;
  return wh(finding.warehouse_id);
}
