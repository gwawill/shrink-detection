import { useState } from "react";
import { askQuestion } from "../api";
import { useIdText, useNameText } from "../names";

// Each example has a short topic, shown above it on its card.
const EXAMPLES = [
  {
    topic: "Many small losses",
    text: "Why are so many products at W3 coming up a little short?",
  },
  {
    topic: "Write-offs",
    text: "What is going on with the damage write-offs at W2?",
  },
  {
    topic: "Receiving",
    text: "Why do counts at W5 come up short after supplier deliveries?",
  },
];

// D4: turns citations in the answer, like "[2]" or "[1, 3]", into small numbered markers that
// match the numbered sources underneath.
function withCitations(text) {
  if (typeof text !== "string") return text;
  return text.split(/(\[\d+(?:\s*,\s*\d+)*\])/g).map((part, index) => {
    const numbers = part.match(/^\[(.+)\]$/)?.[1].split(/\s*,\s*/);
    if (!numbers) return part;
    return (
      <span className="cites" key={index}>
        {numbers.map((n) => (
          <sup className="cite" key={n}>
            {n}
          </sup>
        ))}
      </span>
    );
  });
}

// Ask in plain English (T16). The answer comes only from the data, with numbered sources.
// Since E4 the page is one centred column, like a search page: the question box, example
// questions as cards until the first answer, then the answer and its sources.
export default function AskBox() {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  // T46: the page shows names; the answer step finds places by id, so names go back to ids.
  const nameText = useNameText();
  const idText = useIdText();

  async function submit(event) {
    event.preventDefault();
    if (question.trim().length < 3) return;
    setBusy(true);
    setError(null);
    try {
      setAnswer(await askQuestion(idText(question.trim())));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  const cited = answer
    ? answer.sources.filter((s) => answer.cited.includes(s.number))
    : [];

  return (
    <section className="ask-page">
      <div className="ask-hero">
        <span className="ask-mark" aria-hidden="true" />
        <h2>What do you want to know?</h2>
        <p className="muted">
          Answers come only from the incident notes and findings, and name their
          sources.
        </p>
      </div>
      <form className="ask" onSubmit={submit}>
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={nameText(
            "e.g. Why are transfers from W1 to W4 arriving short?",
          )}
          aria-label="Your question"
          maxLength={500}
        />
        <button type="submit" disabled={busy}>
          {busy ? "Thinking…" : "Ask"}
        </button>
      </form>
      {!answer && !busy && (
        <div className="examples">
          {EXAMPLES.map((example) => (
            <button
              type="button"
              key={example.text}
              className="example"
              onClick={() => setQuestion(nameText(example.text))}
            >
              <span className="example-topic">{example.topic}</span>
              {nameText(example.text)}
            </button>
          ))}
        </div>
      )}
      {busy && (
        <div className="answer answer-pending" aria-live="polite">
          <p className="thinking">Reading the notes and findings…</p>
          <span className="skeleton" />
          <span className="skeleton" />
          <p className="muted small">
            The first question can take about 15 seconds.
          </p>
        </div>
      )}
      {error && <p className="error">{error}</p>}
      {answer && !busy && (
        <div className={`answer${answer.dont_know ? " answer-unknown" : ""}`}>
          <div className="answer-head">
            <span className="answer-label">
              {answer.dont_know ? "No answer" : "AI answer"}
            </span>
            {!answer.dont_know && cited.length > 0 && (
              <span className="answer-grounded">
                Grounded in {cited.length} source{cited.length === 1 ? "" : "s"}
              </span>
            )}
          </div>
          <p className="answer-text">
            {withCitations(nameText(answer.answer))}
          </p>
          {answer.dont_know && (
            <p className="muted small">
              The answer step only uses the notes and findings it finds, so it
              says so rather than guess. Try naming a warehouse or a product.
            </p>
          )}
          {cited.length > 0 && (
            <ol className="sources">
              {cited.map((s) => (
                <li key={s.number}>
                  <span className="source-number">{s.number}</span>
                  <div>
                    <span className="source-id">
                      {s.kind.replace("_", " ")} · {s.source_id}
                    </span>
                    {nameText(s.text)}
                  </div>
                </li>
              ))}
            </ol>
          )}
        </div>
      )}
    </section>
  );
}
