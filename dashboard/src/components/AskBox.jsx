import { useState } from "react";
import { askQuestion } from "../api";
import { useIdText, useNameText } from "../names";
import Panel from "./Panel";

const EXAMPLES = [
  "Why is W3 losing stock of its expensive products?",
  "What is going on with the damage write-offs at W2?",
  "Why do counts at W5 come up short after supplier deliveries?",
];

// Ask in plain English (T16). The answer comes only from the data, with numbered sources.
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

  const cited = answer ? answer.sources.filter((s) => answer.cited.includes(s.number)) : [];

  return (
    <Panel
      title="Ask a question"
      subtitle="Answered only from the incident notes and findings, with sources"
    >
      <form className="ask" onSubmit={submit}>
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder={nameText("e.g. Why are transfers from W1 to W4 arriving short?")}
          maxLength={500}
        />
        <button type="submit" disabled={busy}>
          {busy ? "Thinking…" : "Ask"}
        </button>
      </form>
      <div className="examples">
        {EXAMPLES.map((example) => (
          <button
            type="button"
            key={example}
            className="example"
            onClick={() => setQuestion(nameText(example))}
          >
            {nameText(example)}
          </button>
        ))}
      </div>
      {busy && (
        <p className="muted thinking">Thinking… the first question can take about 15 seconds.</p>
      )}
      {error && <p className="error">{error}</p>}
      {answer && !busy && (
        <div className="answer">
          <span className="answer-label">Answer</span>
          <p className="answer-text">{nameText(answer.answer)}</p>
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
    </Panel>
  );
}
