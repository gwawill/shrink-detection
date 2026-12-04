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
  many_small_losses: "Many small losses at one warehouse",
  employee_writeoffs: "One employee's write-offs",
  transfer_mismatch: "Transfers arriving short",
  one_dock: "Short deliveries at one dock",
  unexplained: "Unexplained",
  discovered: "Found by an adopted rule", // T41
};

export const patternLabel = (pattern) => PATTERN_LABELS[pattern] ?? pattern;

// Shorter names for narrow table columns.
export const PATTERN_SHORT = {
  many_small_losses: "Small losses",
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

// "Nike Reno Distribution Center" -> "Reno", for tight spaces like chart labels. Any other name
// is shown as it is.
export const cityName = (name) => name?.match(/(\S+) Distribution Center$/)?.[1] ?? name;

// The fixed order the patterns are drawn in, everywhere a chart splits a loss by pattern (E2).
// The order never changes with the data, so a pattern always keeps its place and colour.
// "Unexplained" is the neutral grey, so it always comes last.
export const PATTERN_ORDER = [
  "one_dock",
  "transfer_mismatch",
  "many_small_losses",
  "employee_writeoffs",
  "discovered",
  "unexplained",
];

// The money lost by pattern, counted like the map and the headline (D5): each pattern finding's
// loss, plus the product losses no pattern explains or that an adopted rule found. Product
// findings a pattern already explains are left out, so nothing is counted twice. Returns
// [{ pattern, value }] in PATTERN_ORDER.
export function lossByPattern(findings) {
  const totals = new Map();
  for (const f of findings ?? []) {
    const counts =
      (f.level !== "product" && f.level !== "rule") ||
      (f.level === "product" && (f.pattern === "unexplained" || f.pattern === "discovered"));
    if (counts && f.value) totals.set(f.pattern, (totals.get(f.pattern) ?? 0) + f.value);
  }
  return [...totals.entries()]
    .map(([pattern, value]) => ({ pattern, value }))
    .sort((a, b) => patternRank(a.pattern) - patternRank(b.pattern));
}

function patternRank(pattern) {
  const index = PATTERN_ORDER.indexOf(pattern);
  return index === -1 ? PATTERN_ORDER.length : index;
}
