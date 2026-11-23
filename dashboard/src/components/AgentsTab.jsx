import { useState } from "react";
import { useApi } from "../api";
import { formatDateTime } from "../format";
import { Status } from "./Panel";
import RunDetail, { ConfidencePill, PatternChip, StatusPill, subjectLabel } from "./RunDetail";
import { ShowMore, useFirstRows } from "./ShowMore";

const REFRESH_MS = 10000;

// The Agents tab (T27, FR-17): every agent run, newest first. Click a run to see its case file
// and the timeline of what the agent did. Shown inside DataTabs.
export default function AgentsTab() {
  const [selected, setSelected] = useState(null);
  const { data, error, loading } = useApi("/runs?limit=50", REFRESH_MS);
  const rows = useFirstRows(data);

  if (selected !== null) {
    return <RunDetail runId={selected} onBack={() => setSelected(null)} />;
  }

  return (
    <>
      <p className="tab-intro">
        The investigator agent explains risk scores, findings and live alerts. Click a run to see
        its case file and every step it took. Refreshes every 10 seconds.
      </p>
      <Status loading={loading} error={error}>
        {rows.total === 0 ? (
          <p className="muted">
            No agent runs yet. They appear after the daily Job, or when the live watcher picks up
            an alert.
          </p>
        ) : (
          <>
            <table className="run-list">
              <thead>
                <tr>
                  <th>Started</th>
                  <th>Investigated</th>
                  <th>Trigger</th>
                  <th>Status</th>
                  <th>Pattern</th>
                  <th>Confidence</th>
                  <th className="right">Steps</th>
                </tr>
              </thead>
              <tbody>
                {rows.shown.map((run) => (
                  <tr
                    key={run.run_id}
                    className="clickable"
                    tabIndex={0}
                    onClick={() => setSelected(run.run_id)}
                    onKeyDown={(event) => event.key === "Enter" && setSelected(run.run_id)}
                  >
                    <td>{formatDateTime(run.started_at)}</td>
                    <td>
                      <strong>{subjectLabel(run)}</strong>
                    </td>
                    <td className="muted-cell">{run.trigger}</td>
                    <td>
                      <StatusPill status={run.status} />
                    </td>
                    <td>{run.pattern ? <PatternChip pattern={run.pattern} /> : "–"}</td>
                    <td>{run.confidence ? <ConfidencePill level={run.confidence} /> : "–"}</td>
                    <td className="right">{run.tool_calls}</td>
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
