# ShrinkDetection — instructions for Claude

These add to my global instructions in `~/.claude/CLAUDE.md`. Where the two disagree, this file
wins.

## What this project is

A hands-on rebuild of an inventory "shrink" detection and prediction system, built so I can learn
the technologies by using them.

"Shrink" is retail stock that has gone missing: the gap between how much stock the computer
system says we have and how much is really there when people count it. It comes from theft,
damage, receiving or shipping mistakes, wrong scans, data-entry errors and fraud.

The system should answer three questions:

1. Where is stock being lost? (Which warehouse, product, day or process step.)
2. How is it being lost? (What pattern or cause.)
3. Where will it be lost next? (A risk score, so someone can act before it happens.)

The planned flow, built up one step at a time:

```
Stock events (receiving, shipping, transfers, sales, returns, counts, manual adjustments)
        |
        v
Data pipeline:  Bronze (raw, as it arrived) -> Silver (cleaned, joined) -> Gold (ready to analyse)
        |
   +----+--------------------+
   v                         v
Detection and prediction     Question answering (RAG)
- expected vs counted stock  - reports and notes made searchable
- unusual patterns           - ask questions in plain English
- future risk score
   |                         |
   +-----------+-------------+
               v
        Dashboards and alerts
```

The core rule for finding loss:

```
expected stock = received - shipped - sold + returned
shrink         = expected stock - counted stock
```

The tech stack has not been chosen yet. We will pick each tool when we reach the step that needs
it, and record the choice in this file.

Hard constraint: I cannot use Docker. Every tool must install and run directly on Windows, with
no containers. Kubernetes is out of scope, because it only makes sense with containers.

Chosen: Kafka is hosted on Aiven (a cloud service that runs Kafka for us), not installed locally.

Chosen: Supabase (hosted Postgres) is the serving database. It holds the finished results the API
and dashboard read, the live alerts, and the RAG search index (using pgvector). Databricks stays
in charge of the pipeline and model training.

Chosen: the data pipeline (Bronze, Silver and Gold, using PySpark and Delta Lake) runs on
Databricks Free Edition, in the cloud. Until real data exists, we will generate realistic fake
data, because there is no real Nike data and there never will be.

## How to explain things to me

I am building this to learn, so the explanation matters as much as the code.

**You must always give me fully understandable and human friendly context, not densely complex
sentences.** This applies to every message, report and code comment you write for me.

**Always write in plain, friendly English.** Short sentences. One idea per sentence. Explain it the
way a patient colleague would at a whiteboard, not the way a reference manual would. If a sentence
needs to be read twice, rewrite it.

**Explain every new technical term or trick the first time it comes up.** Give a simple summary
of one to three sentences: what it is, and why we are using it here. Use an everyday comparison
when one fits. For example:

> **Delta Lake** — a way of storing data tables as files that still behaves like a careful
> database. If a write fails halfway, the table is not left half-broken. We use it so our Bronze,
> Silver and Gold tables stay trustworthy.

This includes small tricks in the code, not just big tools. If you use something like a window
function, a context manager or a broadcast join, explain it in a line or two.

**Do not re-explain terms I have already learned** in the same conversation. A short reminder is
enough.

**Show the why before the how.** Before writing code for a step, say in a few sentences what
problem it solves and how it fits into the flow above.

## Where term explanations go

Show the term summaries directly in your message to me, as part of each step's report. Do not
create a glossary file or any other file to store them.

## Private files

`nike.md` is my personal background notes. It is gitignored on purpose and must never be
committed. Use it for context, but do not copy its wording into files in the repo.

## Working style

My global rules apply here: one step per branch and per commit, report and stop after each step,
and I run every `git add`, `git commit`, `git push` and `git merge` myself.
