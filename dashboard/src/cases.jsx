// The agents' results on the rows they explain (T33), and the buttons that ask for one (T35).
// See specs/agent.md, section 9.
//
// CaseProvider loads every case file once from GET /cases and refreshes it every 10 seconds.
// Any component inside it can then ask "is there a case for this item?" with useCases(). That
// sharing works through a React "context": one value that every component below the provider
// can read, without passing it down by hand through each component in between.
import { createContext, useContext, useMemo, useState } from "react";
import { postJson, useApi } from "./api";
import { useNameText } from "./names";
import RunDetail, { ConfidencePill, PatternChip } from "./components/RunDetail";

const REFRESH_MS = 10000;
// Exported so a table can ask "is there a case for this row?" when filtering (D3).
export const CaseContext = createContext({
  caseFor: () => null,
  cases: [],
  loading: false,
  reload: () => {},
});

export function CaseProvider({ children }) {
  const { data, loading, reload } = useApi("/cases?limit=500", REFRESH_MS);

  // A lookup table, rebuilt only when new data arrives: "risk_score|W3:P153" -> its case.
  // useMemo keeps the same table between renders until `data` changes.
  const value = useMemo(() => {
    const byKey = new Map((data ?? []).map((c) => [`${c.subject_type}|${c.subject_id}`, c]));
    // E2: the whole list too, newest first, for the overview's latest cases.
    return {
      caseFor: (type, id) => byKey.get(`${type}|${id}`) ?? null,
      cases: data ?? [],
      loading, // G2: true until the first answer, so "No cases yet" is never said too early
      reload,
    };
  }, [data, loading, reload]);

  return <CaseContext.Provider value={value}>{children}</CaseContext.Provider>;
}

// What the agent concluded about one item, shown under that item. `type` and `id` name the item
// the way the agents do: ("risk_score", "W3:P153"), ("alert", "12") or ("finding", "P-W5-...").
//
// Without a case it offers "Investigate"; with one, "Evidence" and, inside that, "Re-check".
// Either button asks the API (POST /investigations) and then shows that run's steps as they
// arrive. The API decides whether to start a new run or hand back one that exists.
export function AgentResult({ type, id }) {
  const { caseFor, reload } = useContext(CaseContext);
  const found = caseFor(type, id);
  const nameText = useNameText(); // T46: names instead of ids in the agent's sentences
  const [shownRun, setShownRun] = useState(null); // the run whose steps are open, if any
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);

  async function ask(recheck) {
    setBusy(true);
    setMessage(null);
    const answer = await postJson("/investigations", {
      subject_type: type,
      subject_id: id,
      recheck,
    });
    setBusy(false);
    if (answer.ok) setShownRun(answer.body.run_id);
    else setMessage(answer.error);
  }

  const detail = shownRun !== null && (
    <div className="agent-detail">
      {found && shownRun === found.run_id && (
        <button
          type="button"
          className="agent-more agent-recheck"
          disabled={busy}
          onClick={() => ask(true)}
          title="Start a fresh investigation of this item"
        >
          {busy ? "Starting…" : "↻ Re-check"}
        </button>
      )}
      <RunDetail
        runId={shownRun}
        onBack={() => setShownRun(null)}
        onFinished={reload}
        backLabel="▴ Hide steps"
      />
    </div>
  );
  const note = message && <p className="agent-message">{message}</p>;

  // D4: not investigated yet: one quiet line with an AI action, instead of a full strip.
  if (!found) {
    return (
      <>
        <div className="agent-line agent-none">
          <span className="agent-none-text">Not investigated yet</span>
          {shownRun === null && (
            <button type="button" className="ai-button" disabled={busy} onClick={() => ask(false)}>
              <span className="ai-spark" aria-hidden="true" />
              {busy ? "Starting…" : "Investigate with AI"}
            </button>
          )}
        </div>
        {note}
        {detail}
      </>
    );
  }

  // D4: the agent's conclusion, read top to bottom: who said it and how sure, what it found,
  // and what to do next.
  return (
    <>
      <div className="agent-line">
        <div className="agent-head">
          <span className="agent-tag">Agent</span>
          <ConfidencePill level={found.confidence} />
          {found.status !== "finished" && (
            <span className="agent-partial" title="The agent stopped early">
              Partly checked
            </span>
          )}
        </div>
        <p className="agent-cause">{nameText(found.likely_cause)}</p>
        <div className="agent-foot">
          {found.next_action ? (
            <p className="agent-next">
              <span className="agent-next-label">Next</span>
              {nameText(found.next_action)}
            </p>
          ) : (
            <span />
          )}
          {shownRun === null && (
            <button type="button" className="agent-link" onClick={() => setShownRun(found.run_id)}>
              See evidence
              <span aria-hidden="true">→</span>
            </button>
          )}
        </div>
      </div>
      {note}
      {detail}
    </>
  );
}

// E3: the agent's verdict in one table cell: the pattern it named, or a quiet "Not
// investigated". The full result is in the row's side panel.
export function AgentVerdict({ type, id }) {
  const { caseFor } = useContext(CaseContext);
  const found = caseFor(type, id);
  if (!found) return <span className="cell-sub">Not investigated</span>;
  return <PatternChip pattern={found.pattern} />;
}
