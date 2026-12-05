import { useState } from "react";
import { postJson, useApi } from "../api";
import { formatDateTime } from "../format";
import { useNameText } from "../names";
import Drawer, { rowProps } from "./Drawer";
import { Status } from "./Panel";
import RunDetail, { ConfidencePill, PatternChip, StatusPill, subjectLabel } from "./RunDetail";
import { NoMatches, SortHeader, Toolbar, useTable } from "./TableControls";

const REFRESH_MS = 10000;

// The Agent activity page (T27, FR-17, renamed in T33): every agent run, newest first. Click a
// run to see its case file and the timeline of what the agent did, in a side panel since E3.
// The "Look for new patterns" button (T39) starts the explorer and opens its run.
export default function AgentsTab() {
  const [selected, setSelected] = useState(null);
  const [starting, setStarting] = useState(false);
  const [message, setMessage] = useState(null);
  const { data, error, loading } = useApi("/runs?limit=50", REFRESH_MS);
  const nameText = useNameText(); // T46
  // D3: search what was investigated, filter by status, sort by time, subject or steps. (Hooks
  // run before the early return below, as React requires.)
  const table = useTable(data, {
    searchText: (run) =>
      [subjectLabel(run, nameText), run.kind, run.trigger, run.pattern ?? ""].join(" "),
    filters: [
      { key: "finished", label: "Finished", test: (run) => run.status === "finished" },
      { key: "running", label: "Running", test: (run) => run.status === "running" },
      { key: "unfinished", label: "Stopped early", test: (run) => run.status === "unfinished" },
      { key: "failed", label: "Failed", test: (run) => run.status === "failed" },
    ],
    sorts: {
      started: (run) => new Date(run.started_at).getTime(),
      subject: (run) => subjectLabel(run, nameText),
      steps: (run) => run.tool_calls,
    },
    defaultSort: { key: "started", direction: "desc" },
  });

  const shownRun = (data ?? []).find((run) => run.run_id === selected);

  async function lookForPatterns() {
    setStarting(true);
    setMessage(null);
    const answer = await postJson("/discoveries", {});
    setStarting(false);
    if (answer.ok) setSelected(answer.body.run_id);
    else setMessage(answer.error);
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
        results also appear in each risk, alert and loss. Click a run to see every step it took.
        Refreshes every 10 seconds.
      </p>
      <Status loading={loading} error={error}>
        {table.total === 0 ? (
          <p className="muted">
            No agent runs yet. They appear after the daily Job, or when the live watcher picks up an
            alert.
          </p>
        ) : (
          <>
            <Toolbar table={table} placeholder="Search runs" noun="runs" />
            {table.rows.length === 0 ? (
              <NoMatches table={table} />
            ) : (
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <SortHeader table={table} column="started">
                        Started
                      </SortHeader>
                      <SortHeader table={table} column="subject">
                        Investigated
                      </SortHeader>
                      <th className="hide-sm">Trigger</th>
                      <th>Status</th>
                      <th>Pattern</th>
                      <th className="hide-sm">Confidence</th>
                      <SortHeader table={table} column="steps" className="right hide-sm">
                        Steps
                      </SortHeader>
                    </tr>
                  </thead>
                  <tbody>
                    {table.rows.map((run) => (
                      <tr
                        key={run.run_id}
                        {...rowProps(selected === run.run_id, () => setSelected(run.run_id))}
                      >
                        <td className="nowrap muted-cell">{formatDateTime(run.started_at)}</td>
                        <td>
                          <span className="cell-title">{subjectLabel(run, nameText)}</span>
                        </td>
                        <td className="muted-cell hide-sm">{run.trigger}</td>
                        <td>
                          <StatusPill status={run.status} />
                        </td>
                        <td>{run.pattern ? <PatternChip pattern={run.pattern} /> : "–"}</td>
                        <td className="hide-sm">
                          {run.confidence ? <ConfidencePill level={run.confidence} /> : "–"}
                        </td>
                        <td className="right num hide-sm">{run.tool_calls}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}
      </Status>
      <Drawer
        open={selected !== null}
        kicker={selected !== null && `Agent run ${selected}`}
        title={shownRun ? subjectLabel(shownRun, nameText) : "Agent run"}
        onClose={() => setSelected(null)}
      >
        {selected !== null && <RunDetail key={selected} runId={selected} />}
      </Drawer>
    </>
  );
}
