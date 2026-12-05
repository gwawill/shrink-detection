import { useCallback, useEffect, useRef, useState } from "react";
import { getJson, postJson } from "../api";
import { formatDateTime, formatPercent, patternLabel } from "../format";
import { useNameText } from "../names";
import { Status } from "./Panel";

const POLL_MS = 2000;
const FULL_RELOAD_EVERY = 3; // also re-read the run itself (status, case file) every 3rd poll

// One run: its case file on top, the timeline of steps underneath (specs/agent.md, 1.3).
// `onBack` shows a back button above the run; leave it out when the run sits in a side panel,
// which has its own close button (E3).
export default function RunDetail({ runId, onBack, backLabel = "← All runs", onFinished }) {
  const { run, steps, error, loading, reload } = useRun(runId);
  const running = run?.status === "running";
  const nameText = useNameText(); // T46: names instead of ids in every sentence

  // Tell the caller once the run is over, so it can show the new case file straight away (T35).
  const status = run?.status;
  useEffect(() => {
    if (status && status !== "running") onFinished?.();
  }, [status, onFinished]);

  return (
    <div className="run-detail">
      {onBack && (
        <button type="button" className="back" onClick={onBack}>
          {backLabel}
        </button>
      )}
      <Status loading={loading} error={error}>
        {run && (
          <>
            <header className="run-header">
              <div>
                <h3>{subjectLabel(run, nameText)}</h3>
                <p className="muted small">
                  Run {run.run_id} · {run.trigger} · started {formatDateTime(run.started_at)}
                  {run.finished_at && ` · took ${seconds(run.started_at, run.finished_at)} s`}
                </p>
              </div>
              <StatusPill status={run.status} />
            </header>

            {run.kind === "discovery" ? (
              <CandidateChecks checks={run.checks ?? []} running={running} onDecided={reload} />
            ) : run.case ? (
              <CaseFile caseFile={run.case} />
            ) : (
              <p className="muted">
                {running ? "No case file yet: the agent is still working." : noCaseReason(run)}
              </p>
            )}

            <h4 className="timeline-title">
              What the agent did{" "}
              <span className="muted small">
                {run.rounds} round(s), {run.tool_calls} tool call(s)
                {run.stop_reason &&
                  run.stop_reason !== "finished" &&
                  ` · stopped: ${run.stop_reason}`}
              </span>
            </h4>
            <ol className="timeline">
              {steps.map((step) => (
                <StepLine key={step.step_id} step={step} />
              ))}
              {running && <li className="thinking">Still working…</li>}
            </ol>
          </>
        )}
      </Status>
    </div>
  );
}

// Loads the run once, then, while it is running, asks only for steps newer than the last one
// it has, every 2 seconds ("polling"). Stops asking as soon as the run is no longer running.
function useRun(runId) {
  const [run, setRun] = useState(null);
  const [steps, setSteps] = useState([]);
  const [error, setError] = useState(null);
  const [loading, setLoading] = useState(true);
  const lastStep = useRef(0); // a "ref" keeps a value between renders without re-rendering

  const loadAll = useCallback(async () => {
    const body = await getJson(`/runs/${runId}`);
    setRun(body);
    setSteps(body.steps);
    lastStep.current = body.steps.at(-1)?.step_id ?? 0;
    return body.status;
  }, [runId]);

  useEffect(() => {
    let timer = null;
    let polls = 0;
    let stopped = false;

    async function poll() {
      try {
        polls += 1;
        const newer = await getJson(`/runs/${runId}/steps?after=${lastStep.current}`);
        if (newer.length) {
          lastStep.current = newer.at(-1).step_id;
          setSteps((old) => [...old, ...newer]);
        }
        // A result step means the case file is in; otherwise check the status now and then.
        const finishedNow = newer.some((step) => step.kind === "result");
        if (finishedNow || polls % FULL_RELOAD_EVERY === 0) {
          if ((await loadAll()) !== "running") return; // done: stop polling
        }
        if (!stopped) timer = setTimeout(poll, POLL_MS);
      } catch (err) {
        setError(err.message);
      }
    }

    loadAll()
      .then((status) => {
        setLoading(false);
        if (status === "running" && !stopped) timer = setTimeout(poll, POLL_MS);
      })
      .catch((err) => {
        setError(err.message);
        setLoading(false);
      });

    return () => {
      stopped = true; // the page moved on: stop polling
      clearTimeout(timer);
    };
  }, [runId, loadAll]);

  // Re-read the run, for example after a manager adopts one of its rules (T40).
  const reload = useCallback(() => loadAll().catch((err) => setError(err.message)), [loadAll]);

  return { run, steps, error, loading, reload };
}

function CaseFile({ caseFile }) {
  const nameText = useNameText();
  return (
    <section className="case">
      <div className="case-top">
        <PatternChip pattern={caseFile.pattern} />
        <ConfidencePill level={caseFile.confidence} />
      </div>
      {/* D4: the case file reads like a brief: the conclusion, why the agent is this sure, the
          evidence it cites, how the critic's objections were settled, and what to do next. */}
      <h4 className="case-label">Likely cause</h4>
      <p className="case-cause">{nameText(caseFile.likely_cause)}</p>
      {caseFile.confidence_reason && (
        <div className="case-why">
          <span className="case-why-label">Why this confidence</span>
          {nameText(caseFile.confidence_reason)}
        </div>
      )}
      {caseFile.evidence?.length > 0 && (
        <>
          <h4>Evidence</h4>
          <ul className="evidence">
            {caseFile.evidence.map((claim) => (
              <li key={claim}>{nameText(claim)}</li>
            ))}
          </ul>
        </>
      )}
      {caseFile.objections_answered && (
        <>
          <h4>Critic's objections</h4>
          <p className="case-objections">{nameText(caseFile.objections_answered)}</p>
        </>
      )}
      {caseFile.next_action && (
        <div className="next-action">
          <span className="next-action-label">Recommended next step</span>
          {nameText(caseFile.next_action)}
        </div>
      )}
    </section>
  );
}

const STEP_KIND = {
  tool_call: "looked up",
  result: "handed in the case",
  reminder: "was reminded to use a tool",
  error: "hit an error",
};

// D4: which kind of agent took a step, for the coloured chip on each step: the team's lead
// (coordinator), its reviewer (critic), its four specialists, or a single agent working alone.
const SPECIALISTS = new Set(["theft", "writeoffs", "transfers", "receiving"]);

function agentRole(agent) {
  if (agent === "coordinator") return "lead";
  if (agent === "critic") return "critic";
  if (SPECIALISTS.has(agent)) return "specialist";
  return "solo";
}

function StepLine({ step }) {
  const nameText = useNameText();
  const label = step.result_summary?.match(/^\[step \d+\]/)?.[0];
  const summary = label ? step.result_summary.slice(label.length).trim() : step.result_summary;
  return (
    <li className={`step step-${step.kind}`}>
      <div className="step-head">
        <span className={`agent-chip agent-role-${agentRole(step.agent)}`}>{step.agent}</span>
        <span className="step-round">Round {step.round}</span>
        {label && <span className="step-label">{label}</span>}
      </div>
      <p>
        <strong>
          {STEP_KIND[step.kind] ?? step.kind}
          {step.tool_name && step.kind !== "result" && <code> {step.tool_name}</code>}
        </strong>
        {step.reason && <span className="muted"> because {nameText(lowerFirst(step.reason))}</span>}
      </p>
      {summary && step.kind !== "result" && <p className="step-summary">{nameText(summary)}</p>}
      {step.arguments && Object.keys(step.arguments).length > 0 && (
        <details>
          <summary className="small muted">Details</summary>
          <pre>{JSON.stringify(step.arguments, null, 2)}</pre>
          {step.result_rows != null && <p className="small muted">{step.result_rows} row(s)</p>}
        </details>
      )}
    </li>
  );
}

// ---- small pieces shared with the runs list ----------------------------------------------

// `nameText` (from useNameText, T46) turns ids into names, such as "Risk score Nike Reno
// Distribution Center · Nike Pegasus 7".
export function subjectLabel(run, nameText = (text) => text) {
  if (run.subject_type === "risk_score") {
    return `Risk score ${nameText(run.subject_id.replace(":", " · "))}`;
  }
  if (run.subject_type === "alert") return `Live alert #${run.subject_id}`;
  if (run.subject_type === "finding") return `Finding ${run.subject_id}`;
  if (run.kind === "discovery") return "Discovery run";
  return run.kind;
}

export function StatusPill({ status }) {
  return <span className={`status status-${status}`}>{status}</span>;
}

export function ConfidencePill({ level }) {
  return <span className={`confidence confidence-${level}`}>{level} confidence</span>;
}

export function PatternChip({ pattern }) {
  return (
    <span className="chip" data-pattern={pattern === "unknown" ? "unexplained" : pattern}>
      {pattern === "unknown" ? "Unknown cause" : patternLabel(pattern)}
    </span>
  );
}

function noCaseReason(run) {
  if (run.status === "failed") return `The run failed: ${run.error ?? "unknown error"}`;
  return `No case file: ${run.stop_reason ?? "the run ended without one"}.`;
}

function seconds(from, to) {
  return Math.round((new Date(to) - new Date(from)) / 1000);
}

function lowerFirst(text) {
  return text.charAt(0).toLowerCase() + text.slice(1);
}

// A discovery run's result (T31): the rules it proposes, each scored on the development period
// (which the agent tuned on) and the held-out period (which it never saw). Read-only: a person
// reads them and decides whether a rule should join detection.
// The explorer's proposed rules (T31), as cards a manager can read (T39, FR-28): the theory in
// plain words first, then how often the rule was right on data it never saw scores for. The
// SQL and the development-period scores are for the curious, under "Details".
function CandidateChecks({ checks, running, onDecided }) {
  if (checks.length === 0) {
    return (
      <p className="muted">
        {running
          ? "No rules yet: the agent is still exploring."
          : "The agent proposed no rules: none of its guesses held up on past data."}
      </p>
    );
  }
  return (
    <section className="rule-cards">
      <h4>Proposed rules</h4>
      {checks.map((check) => (
        <article className="rule-card" key={check.check_id}>
          <div className="rule-head">
            <h5>{check.name}</h5>
            <RuleDecision check={check} onDecided={onDecided} />
          </div>
          <p>{check.hypothesis}</p>
          <ul className="rule-scores">
            <li>
              <strong>{outOfTen(check.heldout_precision)}</strong> on later data: of the places it
              flagged, how many really lost stock
            </li>
            <li>
              <strong>{formatPercent(check.heldout_explained_loss)}</strong> of the lost money it
              explains
            </li>
            <li>
              <strong>{formatPercent(check.heldout_overlap)}</strong> already caught by the four
              known patterns (lower means more new)
            </li>
          </ul>
          <details>
            <summary className="small muted">Details</summary>
            <p className="small muted">
              On the earlier data the explorer could test against: right{" "}
              {formatPercent(check.dev_precision)} of the time, explaining{" "}
              {formatPercent(check.dev_explained_loss)} of the loss, overlap{" "}
              {formatPercent(check.dev_overlap)}.
            </p>
            <pre>{check.sql}</pre>
          </details>
        </article>
      ))}
    </section>
  );
}

// 0.7 -> "Right 7 times out of 10".
function outOfTen(share) {
  return share == null ? "Not scored" : `Right ${Math.round(share * 10)} times out of 10`;
}

// A manager's decision on one rule (T40): "Use this rule" or "Stop using". The API refuses
// rules right fewer than 5 times out of 10 on later data, and says why under the card.
const RULE_STATUS = {
  proposed: "Not in use",
  adopted: "In use by daily detection",
  retired: "Retired",
};

function RuleDecision({ check, onDecided }) {
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const status = check.status ?? "proposed";
  const adopted = status === "adopted";

  async function decide() {
    setBusy(true);
    setMessage(null);
    const answer = await postJson(`/checks/${check.check_id}/${adopted ? "retire" : "adopt"}`, {});
    setBusy(false);
    if (answer.ok) onDecided?.();
    else setMessage(answer.error);
  }

  return (
    <div className="rule-decision">
      <span className={`rule-status rule-${status}`}>{RULE_STATUS[status] ?? status}</span>
      <button type="button" className="agent-more" disabled={busy} onClick={decide}>
        {busy ? "Saving…" : adopted ? "Stop using" : "Use this rule"}
      </button>
      {message && <p className="agent-message">{message}</p>}
    </div>
  );
}
