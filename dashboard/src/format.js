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

// D2: how long ago something happened, the way people say it: "just now", "12 min ago",
// "3 h ago", "5 days ago". Returns "–" when there is no time.
export function formatAgo(value, now = Date.now()) {
  if (!value) return "–";
  const minutes = Math.max(0, Math.round((now - new Date(value).getTime()) / 60000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

// "$121,428" -> "$121K", for tight spaces like chart labels.
const compactMoney = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  notation: "compact",
  maximumFractionDigits: 1,
});

export const formatMoneyShort = (value) => (value == null ? "–" : compactMoney.format(value));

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
