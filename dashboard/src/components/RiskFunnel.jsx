// The risk funnel (H4): every product the model scored for the next 30 days, narrowing to the
// ones at 10%, 20% and 30% risk or more, and how many of the riskiest the agents have looked
// into. It answers "how much is there to worry about, and are we on it?"
//
// Each stage is inside the one above (src/funnel.js), so the shape can only narrow. Its width
// follows the square root of the count, because 19 out of 1,000 drawn to scale would be a
// sliver too thin to see; the exact count and its share are always written beside it.
//
// It follows the warehouse filter, from /risk-scores (the riskiest first, at most 1,000).
import { useContext } from "react";
import { useApi } from "../api";
import { CaseContext } from "../cases";
import { useFilter } from "../filter";
import { formatNumber, formatPercent } from "../format";
import { funnelStages, investigatedAtTop } from "../funnel.js";
import { withWarehouse } from "../scope.js";
import Panel, { PanelLink } from "./Panel";

const LIMIT = 1000;
const ROW = 58; // each stage's height
const W = 150; // the widest stage
const MIN_W = 30; // room for a two-digit count

export default function RiskFunnel({ className }) {
  const { warehouse: chosen } = useFilter();
  const { data, error, loading } = useApi(withWarehouse(`/risk-scores?limit=${LIMIT}`, chosen));
  const { caseFor } = useContext(CaseContext);

  const stages = funnelStages(data, LIMIT);
  const scored = stages[0].count;
  const top = stages[stages.length - 1];
  const looked = investigatedAtTop(data, (r) =>
    caseFor("risk_score", `${r.warehouse_id}:${r.product_id}`),
  );
  const width = (count) => (scored ? Math.max(MIN_W, W * Math.sqrt(count / scored)) : MIN_W);

  return (
    <Panel
      className={className}
      title="Risk funnel"
      subtitle="Products by their chance of loss in 30 days"
      loading={loading && !data}
      shape="lines"
      error={error}
      action={<PanelLink href="#risks">Risks</PanelLink>}
    >
      {scored === 0 ? (
        <p className="muted">No risk scores yet.</p>
      ) : (
        <>
          <div className="funnel">
            <svg
              className="funnel-shape"
              width={W}
              height={ROW * stages.length}
              viewBox={`0 0 ${W} ${ROW * stages.length}`}
              aria-hidden="true"
            >
              <defs>
                <linearGradient
                  id="funnel-fill"
                  gradientUnits="userSpaceOnUse"
                  x1="0"
                  y1="0"
                  x2="0"
                  y2={ROW * stages.length}
                >
                  <stop offset="0" className="funnel-stop-1" />
                  <stop offset="0.55" className="funnel-stop-2" />
                  <stop offset="1" className="funnel-stop-3" />
                </linearGradient>
              </defs>
              {stages.map((s, i) => {
                const next = stages[i + 1] ?? s;
                const y = i * ROW + 2;
                return (
                  <g key={s.label}>
                    <path
                      className="funnel-stage"
                      d={stagePath(width(s.count), width(next.count), y, ROW - 4)}
                    />
                    <text className="funnel-count" x={W / 2} y={y + ROW / 2} dy="0.1em">
                      {formatNumber(s.count)}
                    </text>
                  </g>
                );
              })}
            </svg>
            <ol className="funnel-labels">
              {stages.map((s, i) => (
                <li key={s.label} style={{ height: ROW }}>
                  <span className="funnel-label">{s.label}</span>
                  <span className="funnel-sub">
                    {i === 0
                      ? s.capped
                        ? `${formatNumber(s.count)} or more`
                        : "every product"
                      : `${formatPercent(s.count / scored)} of all scored`}
                  </span>
                </li>
              ))}
            </ol>
          </div>
          <p className="funnel-note">
            {top.count === 0
              ? "No product is at 30% risk or more."
              : `The agents have investigated ${formatNumber(looked)} of the ${formatNumber(top.count)} at 30% or more.`}
          </p>
        </>
      )}
    </Panel>
  );
}

// One stage: flat across the top at its own width, curving in to the next stage's width at
// the bottom, centred in the box.
function stagePath(top, bottom, y, h) {
  const c = W / 2;
  const [l1, r1, l2, r2] = [c - top / 2, c + top / 2, c - bottom / 2, c + bottom / 2];
  return (
    `M${l1},${y} H${r1} C${r1},${y + h * 0.6} ${r2},${y + h * 0.4} ${r2},${y + h} ` +
    `H${l2} C${l2},${y + h * 0.4} ${l1},${y + h * 0.6} ${l1},${y} Z`
  );
}
