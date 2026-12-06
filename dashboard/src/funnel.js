// The risk funnel's numbers (H4). Every product the model scored, then those at 10% risk or
// more, 20% or more and 30% or more. Each stage sits inside the one above it, because a product
// at 30% is also at 20% and at 10%, so the funnel can only narrow.
//
// The API returns at most `limit` scores (the riskiest first). When it returns exactly that
// many, there may be more, so the first stage is marked `capped` and shown as "1,000 or more".
// The later stages are still exact, as long as the cut-off rank is below the lowest threshold.

export const FUNNEL_THRESHOLDS = [0.1, 0.2, 0.3];

export function funnelStages(risks, limit) {
  const list = risks ?? [];
  const capped = list.length >= limit;
  const stages = [{ label: "Products scored", count: list.length, capped }];
  for (const threshold of FUNNEL_THRESHOLDS) {
    stages.push({
      label: `Risk of ${Math.round(threshold * 100)}% or more`,
      threshold,
      count: list.filter((r) => r.risk_score >= threshold).length,
      capped: false,
    });
  }
  return stages;
}

// How many products in the last stage already have an agent case. `hasCase` answers that for
// one risk score.
export function investigatedAtTop(risks, hasCase) {
  const top = FUNNEL_THRESHOLDS[FUNNEL_THRESHOLDS.length - 1];
  return (risks ?? []).filter((r) => r.risk_score >= top && hasCase(r)).length;
}
