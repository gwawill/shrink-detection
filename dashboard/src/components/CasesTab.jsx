import { useState } from "react";
import { useApi } from "../api";
import { formatDateTime, formatPercent } from "../format";
import { Status } from "./Panel";
import RunDetail, { ConfidencePill, PatternChip, subjectLabel } from "./RunDetail";
import { ShowMore, useFirstRows } from "./ShowMore";

const REFRESH_MS = 10000;

// The Cases tab: what the agents concluded, one line per thing they investigated. Each line is
// the newest case file for that subject, next to the product's risk score today. Click a line to
// see the full case file and every step behind it. Shown inside DataTabs.
export default function CasesTab() {
  const [selected, setSelected] = useState(null);
  const { data, error, loading } = useApi("/cases?limit=50", REFRESH_MS);
  const rows = useFirstRows(data);

  if (selected !== null) {
    return <RunDetail runId={selected} onBack={() => setSelected(null)} />;
  }

  return (
    <>
      <p className="tab-intro">
        What the agents concluded: the likely cause and the next step for each risk, finding or
        live alert they looked into. Click a case to see its evidence.
      </p>
      <Status loading={loading} error={error}>
        {rows.total === 0 ? (
          <p className="muted">
            No case files yet. They appear after the daily Job, or when the live watcher
            investigates an alert.
          </p>
        ) : (
          <>
            <table className="case-list">
              <thead>
                <tr>
                  <th>Investigated</th>
                  <th>Likely cause</th>
                  <th>Next action</th>
                  <th>Confidence</th>
                  <th className="right">Risk now</th>
                  <th>Updated</th>
                </tr>
              </thead>
              <tbody>
                {rows.shown.map((c) => (
                  <tr
                    key={c.run_id}
                    className="clickable"
                    tabIndex={0}
                    onClick={() => setSelected(c.run_id)}
                    onKeyDown={(event) => event.key === "Enter" && setSelected(c.run_id)}
                  >
                    <td>
                      <strong>{subjectLabel(c)}</strong>
                      {c.runs > 1 && <div className="muted-cell">{c.runs} investigations</div>}
                    </td>
                    <td className="case-text">
                      <PatternChip pattern={c.pattern} />
                      <div>{c.likely_cause}</div>
                      {c.status !== "finished" && (
                        <div className="muted-cell">Stopped early: partly checked</div>
                      )}
                    </td>
                    <td className="case-text">{c.next_action ?? "–"}</td>
                    <td>
                      <ConfidencePill level={c.confidence} />
                    </td>
                    <td className="right">
                      {c.risk_score == null ? "–" : formatPercent(c.risk_score)}
                    </td>
                    <td className="muted-cell">{formatDateTime(c.finished_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ShowMore {...rows} />
          </>
        )}
      </Status>
    </>
  );
}
