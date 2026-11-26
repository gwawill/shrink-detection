// The agents' results on the rows they explain (T33, specs/agent.md section 9).
//
// CaseProvider loads every case file once from GET /cases and refreshes it every 10 seconds.
// Any component inside it can then ask "is there a case for this item?" with useCases(). That
// sharing works through a React "context": one value that every component below the provider
// can read, without passing it down by hand through each component in between.
import { createContext, useContext, useMemo, useState } from "react";
import { useApi } from "./api";
import RunDetail, { ConfidencePill } from "./components/RunDetail";

const REFRESH_MS = 10000;
const CaseContext = createContext(() => null);

export function CaseProvider({ children }) {
  const { data } = useApi("/cases?limit=500", REFRESH_MS);

  // A lookup table, rebuilt only when new data arrives: "risk_score|W3:P153" -> its case.
  // useMemo keeps the same table between renders until `data` changes.
  const caseFor = useMemo(() => {
    const byKey = new Map((data ?? []).map((c) => [`${c.subject_type}|${c.subject_id}`, c]));
    return (type, id) => byKey.get(`${type}|${id}`) ?? null;
  }, [data]);

  return <CaseContext.Provider value={caseFor}>{children}</CaseContext.Provider>;
}

// What the agent concluded about one item, shown under that item. `type` and `id` name the item
// the way the agents do: ("risk_score", "W3:P153"), ("alert", "12") or ("finding", "P-W5-...").
export function AgentResult({ type, id }) {
  const caseFor = useContext(CaseContext);
  const [open, setOpen] = useState(false);
  const found = caseFor(type, id);

  if (!found) {
    return <div className="agent-line agent-none">Agent: not investigated yet</div>;
  }

  return (
    <>
      <div className="agent-line">
        <div className="agent-text">
          <p className="agent-cause">
            <span className="agent-tag">Agent</span>
            {found.likely_cause}
          </p>
          {found.next_action && (
            <p className="agent-next">
              <strong>Next:</strong> {found.next_action}
            </p>
          )}
          {found.status !== "finished" && (
            <p className="muted small">The agent stopped early, so this is only partly checked.</p>
          )}
        </div>
        <div className="agent-side">
          <ConfidencePill level={found.confidence} />
          {!open && (
            <button type="button" className="agent-more" onClick={() => setOpen(true)}>
              Evidence ▸
            </button>
          )}
        </div>
      </div>
      {open && (
        <div className="agent-detail">
          <RunDetail
            runId={found.run_id}
            onBack={() => setOpen(false)}
            backLabel="▴ Hide evidence"
          />
        </div>
      )}
    </>
  );
}
