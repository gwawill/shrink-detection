import { useApi } from "../api";
import { formatMoney, formatNumber, patternLabel } from "../format";
import Panel from "./Panel";

// Where stock is lost: the products whose counts keep coming up short (T09), with the pattern
// that explains each one (T10).
export default function ProductFindings() {
  const { data, error, loading } = useApi("/findings?level=product&limit=25");
  return (
    <Panel
      title="Where stock is lost"
      subtitle="Products whose counts came up short, biggest loss first"
      loading={loading}
      error={error}
    >
      <table>
        <thead>
          <tr>
            <th>Where</th>
            <th>Why</th>
            <th className="right">Units</th>
            <th className="right">Value</th>
          </tr>
        </thead>
        <tbody>
          {(data ?? []).map((f) => (
            <tr key={f.finding_id}>
              <td>
                {f.warehouse_id} · {f.product_id}
              </td>
              <td>
                <span className="chip" data-pattern={f.pattern}>
                  {patternLabel(f.pattern)}
                </span>
              </td>
              <td className="right">{formatNumber(f.units)}</td>
              <td className="right">
                <strong>{formatMoney(f.value)}</strong>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Panel>
  );
}
