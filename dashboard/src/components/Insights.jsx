// The overview's insights strip (F4): up to four sentences on what changed and why (the trend,
// the warehouse behind it, its main pattern, and the next step), built by insights.js from data
// the page already loads. Each names the numbers it rests on and links to the detail.
import { useContext } from "react";
import { useApi } from "../api";
import { CaseContext } from "../cases";
import { useFilter } from "../filter";
import { cityName } from "../format";
import { buildInsights } from "../insights";
import { useNames } from "../names";
import { withWarehouse } from "../scope.js";
import { useTrend } from "../trend";

export default function Insights({ className }) {
  const { warehouse: chosen } = useFilter(); // G1: one warehouse, or null for all
  const { weeks } = useTrend(chosen);
  const { data: findings } = useApi("/findings?limit=200");
  const { data: risks } = useApi(withWarehouse("/risk-scores?limit=20", chosen));
  const { caseFor } = useContext(CaseContext);
  const { product, warehouse } = useNames();

  const insights = buildInsights({
    weeks,
    findings,
    risks,
    investigated: (r) => Boolean(caseFor("risk_score", `${r.warehouse_id}:${r.product_id}`)),
    names: {
      product,
      warehouse: (id) => cityName(warehouse(id)) ?? id,
    },
    warehouse: chosen,
  });
  if (!insights.length) return null;

  return (
    <section className={`panel insights${className ? ` ${className}` : ""}`} aria-label="Insights">
      <ul className="insight-list">
        {insights.map((insight) => (
          <li key={insight.key}>
            <a className="insight" href={insight.href}>
              <span className="insight-label" data-tone={insight.tone}>
                {insight.label}
              </span>
              <p className="insight-text">
                {insight.parts.map((part, index) =>
                  typeof part === "string" ? part : <strong key={index}>{part.strong}</strong>,
                )}
              </p>
              <span className="insight-basis">{insight.basis}</span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  );
}
