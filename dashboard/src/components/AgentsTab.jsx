import { useState } from "react";
import { postJson, useApi } from "../api";
import { formatDateTime } from "../format";
import { useNameText } from "../names";
import { Status } from "./Panel";
import RunDetail, { ConfidencePill, PatternChip, StatusPill, subjectLabel } from "./RunDetail";
import { ShowMore, useFirstRows } from "./ShowMore";

const REFRESH_MS = 10000;

// The Agent activity tab (T27, FR-17, renamed in T33): every agent run, newest first. Click a
// run to see its case file and the timeline of what the agent did. The "Look for new patterns"
// button (T39) starts the explorer and opens its run. Shown inside DataTabs.
export default function AgentsTab() {
  const [selected, setSelected] = useState(null);
  const [starting, setStarting] = useState(false);
  const [message, setMessage] = useState(null);
  const { data, error, loading } = useApi("/runs?limit=50", REFRESH_MS);
  const nameText = useNameText(); // T46
  const rows = useFirstRows(data);

  async function lookForPatterns() {
    setStarting(true);
    setMessage(null);
    const answer = await postJson("/discoveries", {});
    setStarting(false);
    if (answer.ok) setSelected(answer.body.run_id);
    else setMessage(answer.error);
  }

  if (selected !== null) {
    return <RunDetail runId={selected} onBack={() => setSelected(null)} />;
  }

  return (
    <>
      <div className="discover-box">
        <div>
          <strong>Look for new kinds of loss</strong>
          <p className="muted small">
            The explorer agent studies the losses no rule explains, guesses what they have in
            common, and tests each guess on past data. It takes up to 20 minutes, and can run twice
            a day.
          </p>
        </div>
        <button type="button" className="agent-more" disabled={starting} onClick={lookForPatterns}>
          {starting ? "Starting…" : "Look for new patterns"}
        </button>
      </div>
      {message && <p className="agent-message">{message}</p>}
      <p className="tab-intro">
        The full log of every agent run, newest first, for anyone curious how the agents work. Their
        results also appear under each risk, alert and pattern. Click a run to see every step it
        took. Refreshes every 10 seconds.
      </p>
      <Status loading={loading} error={error}>
        {rows.total === 0 ? (
          <p className="muted">
            No agent runs yet. They appear after the daily Job, or when the live watcher picks up an
            alert.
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
                      <strong>{subjectLabel(run, nameText)}</strong>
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
