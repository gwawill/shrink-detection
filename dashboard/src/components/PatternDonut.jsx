// Loss by pattern (H3): a donut with all the money lost found so far in the middle, one slice
// per way it was lost, and a legend with each amount and share.
//
// The slices include "Unexplained" (grey), the shortfalls no pattern explains yet, so the ring
// adds up to all the loss found, not only the part the patterns explain. That keeps the
// picture honest: at Allentown, for example, the whole ring is grey.
//
// It is counted like "Loss by warehouse" (lossByPattern, and a transfer route only at the
// warehouse it leaves), from the same /findings request, so the two always agree. It follows
// the warehouse filter. Hover a slice or a legend row to light both up.
import { useMemo, useState } from "react";
import { useApi } from "../api";
import { useFilter } from "../filter";
import { formatMoney, formatPercent, lossByPattern, patternLabel, patternShort } from "../format";
import Panel, { PanelLink } from "./Panel";

const SIZE = 180;
const OUTER = 88;
const INNER = 64;
const GAP = 0.035; // radians left empty between slices, so neighbours never touch

export default function PatternDonut({ className }) {
  const { data: findings, error, loading } = useApi("/findings?limit=1000");
  const { warehouse: chosen } = useFilter();
  const [active, setActive] = useState(null); // the hovered pattern

  const parts = useMemo(
    () =>
      lossByPattern((findings ?? []).filter((f) => !chosen || f.warehouse_id === chosen)).filter(
        (p) => p.value > 0,
      ),
    [findings, chosen],
  );
  const total = parts.reduce((sum, p) => sum + p.value, 0);

  return (
    <Panel
      className={className}
      title="Loss by pattern"
      subtitle="How the loss found so far happened"
      loading={loading && !findings}
      shape="donut"
      error={error}
      action={<PanelLink href="#patterns">Patterns</PanelLink>}
    >
      {total === 0 ? (
        <p className="muted">No loss found here yet.</p>
      ) : (
        <div className="donut" onPointerLeave={() => setActive(null)}>
          <svg
            className="donut-ring"
            viewBox={`0 0 ${SIZE} ${SIZE}`}
            role="img"
            aria-label={`Loss by pattern, ${formatMoney(total)} in all`}
          >
            {slices(parts, total).map((s) => (
              <path
                key={s.pattern}
                className={`donut-slice${active && active !== s.pattern ? " is-dim" : ""}`}
                data-pattern={s.pattern}
                d={s.d}
                onPointerEnter={() => setActive(s.pattern)}
              >
                <title>{`${patternLabel(s.pattern)}: ${formatMoney(s.value)}`}</title>
              </path>
            ))}
            <text className="donut-total" x={SIZE / 2} y={SIZE / 2 - 2} textAnchor="middle">
              {formatMoney(total)}
            </text>
            <text className="donut-caption" x={SIZE / 2} y={SIZE / 2 + 18} textAnchor="middle">
              lost in all
            </text>
          </svg>
          <ul className="donut-legend">
            {parts.map((p) => (
              <li
                key={p.pattern}
                data-pattern={p.pattern}
                className={active && active !== p.pattern ? "is-dim" : ""}
                title={patternLabel(p.pattern)}
                onPointerEnter={() => setActive(p.pattern)}
              >
                <span className="donut-key" aria-hidden="true" />
                <span className="donut-name">{patternShort(p.pattern)}</span>
                <span className="donut-value num">{formatMoney(p.value)}</span>
                <span className="donut-share num">{formatPercent(p.value / total)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Panel>
  );
}

// Each slice as a ring segment: along the outer edge, across, back along the inner edge. A
// lone slice is the whole ring, drawn as two half rings (one arc cannot go all the way round).
function slices(parts, total) {
  const c = SIZE / 2;
  const point = (angle, r) => `${c + r * Math.cos(angle)},${c + r * Math.sin(angle)}`;
  const segment = (a, b) => {
    const large = b - a > Math.PI ? 1 : 0;
    return (
      `M${point(a, OUTER)} A${OUTER},${OUTER} 0 ${large} 1 ${point(b, OUTER)} ` +
      `L${point(b, INNER)} A${INNER},${INNER} 0 ${large} 0 ${point(a, INNER)} Z`
    );
  };
  if (parts.length === 1) {
    const top = -Math.PI / 2;
    return [{ ...parts[0], d: segment(top, top + Math.PI) + segment(top + Math.PI, top) }];
  }
  let start = -Math.PI / 2; // twelve o'clock
  return parts.map((p) => {
    const end = start + (p.value / total) * 2 * Math.PI;
    // A tiny slice keeps at least a sliver, rather than vanishing into its gaps.
    const a = start + Math.min(GAP / 2, (end - start) / 4);
    const b = end - Math.min(GAP / 2, (end - start) / 4);
    start = end;
    return { ...p, d: segment(a, b) };
  });
}
