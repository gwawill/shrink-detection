# Spec — Agentic AI for Shrink Detection

This file adds agentic AI to the PoC, in four parts that build on each other. It says what each
part does, where it runs, what it may touch, how users watch it work, and how we will know it
works.

It follows the same rules as `spec.md`. Requirement IDs (`FR-…`, `NFR-…`, `SC-…`) carry on from
where that file stops, and the build steps carry on from `tasks.md` (which ends at T23).

Nothing in this file is built yet. Today every part of the PoC is a fixed pipeline. Even the
question box (FR-11) works in a single pass: it fetches sources once, asks Llama once, and is
done.

---

## Contents

- [0. Overview](#0-overview)
  - [0.1 What an agent is](#01-what-an-agent-is)
  - [0.2 The four parts and the order we build them](#02-the-four-parts-and-the-order-we-build-them)
  - [0.3 Shared foundation](#03-shared-foundation)
  - [0.4 Rules for every part](#04-rules-for-every-part)
- [Part A — Investigation agent](#part-a--investigation-agent)
- [Part B — SQL analyst tool](#part-b--sql-analyst-tool)
- [Part C — Investigation team](#part-c--investigation-team)
- [Part D — Discovery agent](#part-d--discovery-agent)
- [Appendix — All IDs and build steps](#appendix--all-ids-and-build-steps)

---

## 0. Overview

### 0.1 What an agent is

An **agent** is a language model that works in a loop. It is given a set of **tools**, each one a
small piece of our code that it may ask us to run. In each round it either asks for a tool, such
as "show me the stock events for P104 at W2, grouped by shift", or says it is finished. Our code
runs the tool, hands back the result, and asks again. The model decides what to look at next,
based on what it has just seen.

That suits shrink, because finding a cause is detective work. One clue points to the next. The
current question box cannot follow a trail, because it picks its sources before the model has
seen anything.

### 0.2 The four parts and the order we build them

```
 Part A  Investigation agent      one agent, fixed tools, explains one alert or risk score
   │       (the foundation: loop, limits, saved steps, dashboard timeline)
   ▼
 Part B  SQL analyst tool         a new tool: the agent writes its own read-only SQL
   │
   ├──────────────────────┐
   ▼                      ▼
 Part C  Investigation    Part D  Discovery agent
         team                     hunts for a kind of shrink our detection
   a coordinator, four            does not know about, writes a new check,
   specialists and a critic       and tests it against history
```

| Part | What it adds | How hard | Needs |
|---|---|---|---|
| A | one agent explains each alert and top risk score | medium | nothing new |
| B | the agent can write its own SQL, safely | medium | A |
| C | several agents split the work and argue about it | hard | A, B |
| D | an agent discovers a new pattern and proves it | hardest | A, B |

We build them strictly in this order. Each part is only started once the one before it passes
its checks. If a layer breaks, we then know which one it is. After Part B, we pick C or D next,
depending on how A and B went, and do the other one afterwards if there is time.

### 0.3 Shared foundation

These pieces are built once, in Part A, and reused by every later part. They are designed for
all four parts from the start, so later parts add things but never rebuild them.

**The chat client** (`src/shrink/agent/client.py`). It sends a whole conversation and a list of
tools to Llama 3.3 70B on Databricks, and gets back either text or **tool calls** (requests to
run a named tool with given values). The current `DatabricksChat` in `src/shrink/rag/llm.py`
only sends one system message and one user message, so it cannot do this. The new client posts
to the endpoint's `/invocations` address through the `databricks-sdk` login we already use, so
no new package or account is needed.

**The loop** (`src/shrink/agent/loop.py`). It is one function that runs any agent: given
instructions, a tool set and limits, it repeats "ask, run tools, add results" until the agent
calls its finishing tool or hits a limit. Parts C and D call this same function for each of
their agents, with different instructions and tools.

**The finish line is a tool.** Every agent ends by calling a finishing tool (`submit_case`,
`submit_brief`, and so on) whose arguments are the result's fields. That gives us results in a
fixed shape every time, instead of having to pull them out of free text.

**Every tool asks for a reason.** Each tool has a required `reason` argument: one sentence
saying why the agent wants it ("checking whether the losses cluster on the night shift"). That
sentence is what the dashboard shows. It is the reason the model writes down, not its private
reasoning.

**Runs and steps in Supabase.** Every agent run, of any part, is saved the same way:

`agent_runs`, one row per run:

| Column | Meaning |
|---|---|
| `run_id` | number, primary key |
| `kind` | `investigation`, `team_investigation` or `discovery` |
| `trigger` | `batch`, `live` or `manual` |
| `status` | `running`, `finished`, `unfinished` (hit a limit first) or `failed` (an error stopped it) |
| `model_calls`, `tool_calls` | how much it used |
| `error` | the error text, when `failed` |
| `model`, `started_at`, `finished_at` | for the record |

`agent_steps`, one row per step, saved the moment it happens:

| Column | Meaning |
|---|---|
| `step_id` | number, primary key |
| `run_id` | which run it belongs to |
| `agent` | which agent took the step: `investigator` in Part A; `coordinator`, `theft`, `writeoffs`, `transfers`, `receiving` or `critic` in Part C; `explorer` in Part D |
| `round` | which round of that agent's loop |
| `kind` | `tool_call`, `result`, `reminder`, `summary` or `error` |
| `tool_name`, `arguments` | what was asked for (arguments as JSON) |
| `reason` | the agent's one-sentence reason |
| `result_summary`, `result_rows` | a short version of what came back, and how many rows |
| `created_at` | when it happened |

Each part adds its own result table that points at `run_id`: `investigations` (Part A, also
used by C), and `hypotheses` and `candidate_checks` (Part D).

**One API route for live progress.** `GET /runs/{run_id}/steps?after={step_id}` returns only the
steps newer than the one given. Every dashboard view of a running agent uses it to ask for
updates every 2 seconds (**polling**: asking again and again, rather than being told).

**A fake model for tests.** A stand-in for Llama that plays back scripted replies, so the loop,
limits and parsing can be tested locally without calling Databricks.

### 0.4 Rules for every part

- **NFR-7 — Agents only read the shrink data.** No agent tool changes stock, findings, scores or
  alerts, or sends anything outside the system. Agents write only their own runs, steps and
  results.
- **NFR-8 — Hard limits, always.** Every run has caps on rounds, tool calls, model calls and
  time, set per part. Each tool result is cut to a fixed number of rows and about 1,500
  characters before the model sees it. A run that hits a cap stops and is saved as `unfinished`.
- **NFR-9 — Same model, no new account.** Agents use Llama 3.3 70B on Databricks, through the
  same login as the question box (NFR-3). No new service, key or cost.
- **NFR-10 — Tested loop.** The loop, the limits, the value checks and the result parsing are
  tested locally with the fake model (NFR-6).
- **NFR-11 — Watch the model budget.** Free Edition's hosted models have usage caps whose exact
  size we do not know yet. T24 measures how many calls we can make per minute and per day, and
  each part's limits are set to stay well under that. Every run records its `model_calls`.

---

## Part A — Investigation agent

**Goal:** one agent that explains a live alert or a risk score, and writes a short case file a
loss-prevention analyst can act on.

### A.1 Why

The pattern checks (FR-8) already label every finding and give it a one-line `evidence` text.
So the agent is not mainly there to re-explain findings. Its real value is in two places that
today come with **no explanation at all**:

- **Live alerts** (FR-10). An alert today says only "event X at W3 for P153, risk 0.82". Nobody
  is told why.
- **Risk scores** (FR-9). The model ranks a pair as risky, but the dashboard cannot say what is
  driving it.

For those, the agent pulls the threads together: the related findings, the recent stock gaps,
the recent events by shift, employee and dock, and the incident notes.

### A.2 What it produces

One **investigation** per subject. A subject is one alert, one risk score (a warehouse and
product pair) or one finding. Each investigation ends with a **case file** containing:

- **Likely cause.** Two to four plain sentences.
- **Pattern.** One of the four FR-8 patterns, `expensive_products`, `employee_writeoffs`,
  `transfer_mismatch` or `one_dock`, or `unknown`.
- **Confidence.** `low`, `medium` or `high`, with one sentence saying why.
- **Evidence.** A list of claims, each citing the steps it came from (`[step 3]`).
- **Next action.** One concrete thing a person should do, for example "recount P153 at W3 after
  the next night shift".

### A.3 Requirements

- **FR-14 — Investigate a subject.** Given one subject, the agent runs the loop (A.4) and saves
  an investigation with a case file and a status.
- **FR-15 — Batch trigger.** After each daily publish, the agent investigates up to 10 subjects:
  the top 5 risk scores, then every finding that is not at product level (warehouse, employee,
  route and dock findings, 4 today). It skips a subject that already has a `finished`
  investigation from the last 7 days.
- **FR-16 — Live trigger.** Every new row in `alerts` gets an investigation within about 15
  seconds. If the same warehouse and product pair already has an investigation from the last 6
  hours, the new alert is linked to that one instead of starting another.
- **FR-17 — Show the work.** The dashboard shows each investigation's steps as a timeline that
  grows while the agent works (A.7).
- **NFR-12 — Fixed queries only.** In Part A, every tool is a fixed query written by us, with
  the model filling in only the values (a warehouse id, a number of days). Values are checked
  before the query runs (for example, `W` followed by digits, and days from 1 to 30). Part B
  relaxes this rule for one tool, under its own rules.
- **Limits (NFR-8):** 8 rounds, 12 tool calls and 120 seconds per investigation; 20 rows per tool
  result; 10 subjects per batch run. That is roughly 80 model calls a day or fewer.

### A.4 How the loop works

```
start: instructions + the subject + the list of tools
  │
  ▼
┌─► ask Llama ──► reply asks for tools? ──yes──► check the values, run each tool,
│                        │                       save a step per call, add the results
│                        │                       to the conversation ───────────────┐
│                        no                                                         │
│                        ▼                                                          │
│                reply is submit_case? ──yes──► save case file, status = finished   │
│                        │                                                          │
│                        no (plain text) ──► remind it once to use a tool; a        │
│                                            second time means status = unfinished  │
│                                                                                   │
└──── limits left? (rounds, tool calls, time) ◄─────────────────────────────────────┘
          │ no
          ▼
     ask once more for submit_case with no other tools; save what comes back,
     status = unfinished
```

**Errors do not end the run.** If a tool fails or gets a bad value, the error text is saved as a
step and handed back to the model, so it can try something else. Only a failure of the model
call itself (after one retry) or of Supabase ends the run as `failed`.

**If Llama cannot call tools.** T24 checks that tool calling really works on Free Edition before
anything else is built on it. If it does not, the fallback is to ask the model to reply with a
small JSON object naming the tool and its values, and to parse that ourselves. Everything else
in this file stays the same.

### A.5 The tools

All Part A tools read Supabase. None of them touch Databricks compute, so a live investigation
never has to wake a Databricks cluster. Only the Llama endpoint is called.

| Tool | What it returns | Reads |
|---|---|---|
| `get_subject` | the full row for the subject being investigated | `alerts`, `risk_scores` or `findings` |
| `list_findings` | findings filtered by warehouse, product, employee, dock or pattern | `findings` |
| `get_risk_scores` | risk scores for a warehouse or product, with their ranks | `risk_scores` |
| `list_alerts` | recent alerts for a warehouse or product, last 1 to 72 hours | `alerts` |
| `stock_gaps` | daily expected, counted and gap for one warehouse and product, last 1 to 30 days | `recent_positions` (new) |
| `event_breakdown` | event counts and units for a warehouse (optionally one product and event type), grouped by `shift`, `employee_id`, `dock_id`, `event_type` or `date` | `recent_events` (new) |
| `search_notes` | the 5 closest incident notes and procedures to a short query | `rag_chunks`, same search as FR-11 |
| `submit_case` | ends the investigation with the case file | (writes `investigations`) |

`event_breakdown` returns totals per group, not raw events. The model never has to read
hundreds of rows to see that most losses happen at night.

**Two new small tables, published daily.** Supabase does not hold event-level history today. The
big history stays in Databricks by design (plan section 4). The agent needs a recent slice of
it, so `06_publish` copies two small tables across, in the same transaction as the findings and
risk scores:

- **`recent_positions`** holds the last 30 days of `gold_daily_position`: warehouse, product,
  date, expected, counted, and the gap in units and money. That is about 5 × 200 × 30 = 30,000
  rows.
- **`recent_events`** holds the last 30 days of Silver events, leaving out `sold` events. Sales
  are 80 percent of all events and say little about shrink. That leaves roughly 15,000 rows,
  with the same columns as Silver.

"The last 30 days" means the 30 days up to the newest event in Silver, not up to today. The fake
history ends in mid-2025, while live events arrive with today's date.

**One small change to alerts.** An alert row today has no employee, shift or dock, so the agent
cannot follow those threads from a live alert. The live consumer already has them from the
event, so it adds `employee_id`, `shift` and `dock_id` to each alert row it writes.

### A.6 Where it runs

```
src/shrink/agent/
├── client.py      chat with tools (shared, section 0.3)
├── loop.py        run any agent with instructions, tools and limits (shared)
├── store.py       save runs, steps and results to Supabase as they happen (shared)
├── tools.py       Part A's tools: the list for the model, and the fixed query behind each one
├── investigate.py investigate(subject): Part A's instructions + tools + limits, using loop.py
├── batch.py       FR-15: pick up to 10 subjects and investigate them one by one
└── watch.py       FR-16: watch the alerts table and investigate new alerts
```

The investigation does not care what started it. The two triggers are thin wrappers around the
same `investigate()` function.

- **Batch** runs as a new notebook, `databricks/09_investigate.py`. It is the last task of the
  `shrink-daily` Job, after `08_build_index`, so the search index is fresh before the agent
  searches it. It can also be run on the PC with `uv run python -m shrink.agent.batch`.
- **Live** runs on the PC as `uv run python -m shrink.agent.watch`. Every 5 seconds it looks for
  alerts that have no investigation yet. It is deliberately **not** inside the Kafka consumer.
  An investigation takes tens of seconds, and putting it in the consumer would hold up scoring
  and break the 5-second goal (SC-4).

### A.7 Tables, API and screens

**New tables** (migration `0002`, which also creates the shared tables from section 0.3):

- **`investigations`**, one row per investigation: `run_id`, `subject_type` (`alert`,
  `risk_score` or `finding`), `subject_id` (`W3:P153` for a risk score), `warehouse_id`,
  `product_id`, and the case file: `likely_cause`, `pattern`, `confidence`, `next_action`,
  `evidence` (JSON).
- **`alert_investigations`**, which links each alert to its investigation. This is what lets
  FR-16 point a repeat alert at an existing investigation.

**API** (FR-12):

- `GET /investigations`, filtered by `status`, `subject_type`, `warehouse_id` and `product_id`.
- `GET /investigations/{id}`, the investigation with all its steps.
- `GET /runs/{run_id}/steps?after={step_id}`, the shared progress route (section 0.3).

**Dashboard** (FR-13):

- A new **Investigations** tab lists recent investigations with their status, pattern and
  confidence.
- Opening one shows the case file on top and the timeline of steps underneath. Each step is one
  line, for example "Round 2: checked events at W3 by shift, because losses may cluster at
  night: 41 of 47 missing units were on the night shift." A step can be expanded to show the
  tool's values and result.
- While the status is `running`, the dashboard polls for new steps every 2 seconds and shows a
  "still investigating…" line at the bottom. It stops once the status changes.
- The alerts and risk tables get a small "case" link on rows that have an investigation.

### A.8 How we will know it works

Our fake data has known causes planted in it (FR-2), so we can mark the agent's work against the
answer key. Each planted scenario maps to one pattern:

| Planted scenario (answer key) | Pattern the agent should name |
|---|---|
| `night_theft` | `expensive_products` |
| `fraudulent_adjustments` | `employee_writeoffs` |
| `transfer_leakage` | `transfer_mismatch` |
| `receiving_errors` | `one_dock` |

- **SC-7 — It finds the planted causes.** A check script, `uv run python -m
  shrink.agent.check_cases`, investigates one alert-style subject from each planted scenario. In
  at least 3 of the 4, the case file names the right pattern, and every case cites at least one
  real step.
- **SC-8 — It stays inside its limits.** In the check run and in a week of daily runs, no
  investigation goes over its round, tool-call or time limits.
- **SC-9 — Users can watch it.** After sending a live event that raises an alert, its first step
  appears on the dashboard within 15 seconds, and the case file within 2 minutes.
- **SC-10 — It is honest when stuck.** For a subject with no planted cause (a quiet warehouse and
  product pair), the case file says `unknown` or gives `low` confidence, rather than inventing a
  cause.

### A.9 Build steps

**T24 — Agent loop with tool calling**
- **Builds:** `client.py`, `loop.py` and the fake model, with one throwaway tool.
- **Covers:** FR-14, NFR-8, NFR-9, NFR-10, NFR-11
- **Done when:** tests show the loop stops on its finishing tool, on each limit, and after a
  second plain-text reply. One real call to Llama on Databricks makes a tool call and gets its
  result back, and we write down the usage caps we observed. If the real call cannot use tools,
  we stop and switch to the JSON fallback (A.4) before going on.

**T25 — Tools and the two recent tables**
- **Builds:** `tools.py` with the value checks, `06_publish` copying `recent_positions` and
  `recent_events`, and the three new alert columns written by the live consumer.
- **Covers:** FR-14, NFR-7, NFR-12
- **Done when:** tests show bad values are refused before any query runs, and that results are
  cut to 20 rows. After a publish, Supabase holds both recent tables with the expected row counts.

**T26 — Saving runs, and the batch trigger**
- **Builds:** migration `0002`, `store.py`, `investigate.py`, `batch.py` and
  `databricks/09_investigate.py`.
- **Covers:** FR-15
- **You do:** add `09_investigate` as the last task of `shrink-daily`, after `08_build_index`.
- **Done when:** a scheduled run ends with `09_investigate` green and at most 10 new
  investigations, each with its steps saved. A second run the same day starts none.

**T27 — Live trigger**
- **Builds:** `watch.py` and the `alert_investigations` link.
- **Covers:** FR-16
- **Done when:** sending a live event that raises an alert starts an investigation within 15
  seconds, and a second alert for the same pair within 6 hours is linked rather than started
  again.

**T28 — API and dashboard timeline**
- **Builds:** the API routes, the Investigations tab, the step timeline with polling, and the
  "case" links.
- **Covers:** FR-17, SC-9
- **Done when:** API tests pass, and watching a live investigation on the dashboard shows its
  steps appear one by one, then the case file.

**T29 — Marking it against the answer key**
- **Builds:** `check_cases.py`, which runs the agent on one subject per planted scenario and on
  one quiet subject, and prints PASS or FAIL for SC-7, SC-8 and SC-10.
- **Covers:** SC-7, SC-8, SC-10
- **Done when:** the script prints PASS for all three checks against the real data.

---

## Part B — SQL analyst tool

**Goal:** give agents one powerful extra tool. They can write their own read-only SQL against the
Databricks tables, read the error when a query fails, fix it, and try again.

### B.1 Why

Part A's fixed tools only answer the questions we thought of in advance. They also see only the
last 30 days. Parts C and D need to ask questions nobody prepared, over the whole history. For
example: "which employees record returns on products that had no sales that week?". The only
general way to do that is to let the agent write the query itself.

This is called **text-to-SQL**. The model turns a question into a SQL query. When a query fails,
the error message goes back to the model so it can correct itself. This is a small loop inside
the bigger one, and agents are usually good at it.

It is a tool, not a separate agent. Any agent that is given the `run_sql` tool can use it.

### B.2 Requirements

- **FR-18 — `run_sql` tool.** Given one SQL query and a reason, the tool runs it on a Databricks
  **SQL warehouse** and returns at most 50 rows, the column names, and the total row count. A SQL
  warehouse is Databricks' compute for running SQL queries; Free Edition includes a small
  serverless one. Errors come back as text so the agent can fix its query.
- **FR-19 — `describe_tables` tool.** It returns the allowed tables with their columns, types and
  a one-line meaning for each, so the agent knows what it can query without guessing.
- **NFR-13 — SQL safety, in three layers.** Any one layer is enough to stop a harmful query; we
  use all three.
  1. **Parse before running.** The query is parsed with `sqlglot` (a Python library that reads
     SQL and turns it into a structure we can inspect). It must be exactly one `SELECT`
     statement. Every table it mentions must be on the allow-list (B.3), and it may not call
     functions that read files, such as `read_files`, or mention `/Volumes/` paths.
  2. **A read-only login.** The tool connects as a separate Databricks identity that has only
     `SELECT` permission on the allowed tables, and no access to the Volume. Even a query that
     slipped past layer 1 could not change or read anything else. T30 confirms that Free
     Edition lets us create this identity. If it does not, we stop and decide together whether
     layers 1 and 3 are enough.
  3. **Caps.** A `LIMIT 50` is added if the query has none. Each query may run for at most 30
     seconds, and each run may make at most 15 `run_sql` calls (Part D raises this; see D.4).
- **NFR-14 — Batch only.** `run_sql` is only given to batch agents (Parts C and D, and Part A's
  batch runs). It is not given to live investigations, because waking a sleeping SQL warehouse
  can take longer than the live 15-second goal.

### B.3 Allowed tables

| Table | One row is… |
|---|---|
| `silver_stock_events` | one cleaned stock event (history and live) |
| `gold_daily_position` | one warehouse + product + day: expected, counted, gap |
| `gold_shrink_findings` | one finding |
| `gold_risk_scores` | one risk score |
| `bronze_products`, `bronze_warehouses`, `bronze_employees` | reference data: prices, names, roles |

All of them live in `workspace.shrink_poc`. `silver_quarantine`, the Bronze event tables and
everything in the Volume, including `answer_key.json`, are left off on purpose.

### B.4 Where it runs

`src/shrink/agent/sql.py` holds the check (layer 1) and the call to the SQL warehouse, using the
**Statement Execution API**. That is Databricks' web address for running a SQL query and getting
the rows back, and it is reachable through `databricks-sdk`. The read-only identity's token sits
in `.env` on the PC and in the `shrink-poc` secret scope on Databricks (NFR-5).

Each `run_sql` call is saved as a normal step, with the full query in `arguments`. The dashboard
shows the query in a code box when the step is expanded.

### B.5 How we will know it works

- **SC-11 — Safe and useful.** A test suite of harmful queries is refused before running:
  `DROP`, `UPDATE`, two statements in one, a table not on the list, `read_files`, and a
  `/Volumes/` path. Separately, an agent asked "which warehouse lost the most money in May?"
  reaches the right answer with `run_sql`, fixing at least one failed query along the way if it
  makes one.

### B.6 Build steps

**T30 — Read-only identity and the SQL check**
- **Builds:** the `sqlglot` check, the `describe_tables` text, and a README section on creating
  the read-only identity and granting it `SELECT` on the allowed tables.
- **Covers:** FR-19, NFR-13
- **You do:** create the identity and its token in the Databricks UI, following the README, and
  add the token to `.env` and the secret scope.
- **Done when:** the harmful-query tests are refused by the check, and a manual `DROP TABLE` run
  as the read-only identity is refused by Databricks itself.

**T31 — The `run_sql` tool**
- **Builds:** `sql.py` with the Statement Execution API call, the caps, and errors returned as
  text; `run_sql` added to the batch investigation's tools.
- **Covers:** FR-18, NFR-14, SC-11
- **Done when:** the SC-11 question is answered correctly by a real agent run, and the run's
  steps show every query it tried.

---

## Part C — Investigation team

**Goal:** replace the single investigator with a small team that splits the work, then has its
conclusion challenged before anything is written down.

### C.1 Why

A single agent tends to fix on the first explanation that fits. A team can check every possible
kind of loss in parallel, and a critic can catch the cases where the evidence is weaker than the
case file claims. It is also the most common shape of a "real" multi-agent system, which makes it
worth learning.

There is a cost. A team makes several times more model calls. Whether it is actually better is
an open question, and SC-12 answers it honestly. "The single agent was just as good" is a valid
result.

### C.2 The team

```
                     ┌──────────────┐
  subject ─────────► │ coordinator  │  reads the subject, picks which specialists
                     └──────┬───────┘  are worth asking (1 to 4), and why
             ┌───────────┬──┴────────┬────────────┐
             ▼           ▼           ▼            ▼
         ┌───────┐  ┌──────────┐ ┌──────────┐ ┌──────────┐
         │ theft │  │writeoffs │ │transfers │ │receiving │   each runs the shared loop
         └───┬───┘  └────┬─────┘ └────┬─────┘ └────┬─────┘   with its own instructions,
             └───────────┴─────┬──────┴────────────┘         and ends with submit_brief
                               ▼
                         ┌──────────┐
                         │  critic  │  reads all briefs, may re-check claims with tools,
                         └────┬─────┘  ends with submit_review (objections)
                              ▼
                     ┌──────────────┐
                     │ coordinator  │  weighs briefs and objections, ends with submit_case
                     └──────────────┘
```

- **The coordinator** has no data tools. It has `ask_specialists` (which names the specialists to
  ask, with a reason) and, at the end, `submit_case`. Making it rely on others keeps its job
  clear: plan and decide.
- **Each specialist** is an expert in one kind of loss, matching one FR-8 pattern. It gets Part
  A's tools plus `run_sql` (batch only). It ends with `submit_brief`, which holds a claim ("this
  is / is not night theft"), its evidence citing steps, and a confidence.
- **The critic** gets all briefs, plus `stock_gaps`, `event_breakdown` and `run_sql`, so it can
  re-check a claim rather than just argue with it. It ends with `submit_review`, which lists
  objections like "the night-shift share is 55%, which is barely above the normal 33%".
- **The final case** has the same fields as Part A (A.2), so the dashboard and the SC-7 check
  work unchanged. It adds one field, `objections_answered`, which says how each objection was
  handled.

### C.3 Requirements

- **FR-20 — Team investigation.** For batch subjects, the team runs in the order shown in C.2 and
  saves one investigation (in the same `investigations` table, with `kind =
  team_investigation`). Live alerts keep using the Part A single agent, because the team is too
  slow for the 15-second goal.
- **FR-21 — One debate round at most.** If the critic raises objections, the coordinator may send
  them back to the one specialist concerned once, for a reply. Then it must decide. This stops
  agents arguing in circles.
- **FR-22 — Show who did what.** The dashboard groups the steps by agent, as one lane per agent,
  so a user can see the specialists working side by side and the critic's objections.
- **NFR-15 — Team limits.** At most 6 rounds per specialist, 4 for the critic, 3 for the
  coordinator, and 40 model calls and 10 minutes for the whole team. Specialists run one after
  another by default. A setting allows 2 at a time if T24 showed the model budget allows it.

### C.4 Where it runs

```
src/shrink/agent/team/
├── roles.py       instructions and tool sets for each of the six roles
├── coordinator.py the plan → specialists → critic → decision flow (C.2)
└── tools.py       ask_specialists, submit_brief, submit_review
```

Each role is just a call to the shared `loop.py` with different instructions, tools and limits.
The steps of all six agents go into the same run, told apart by the `agent` column.
`09_investigate` gets a setting to choose `single` or `team`.

### C.5 How we will know it works

- **SC-12 — Compare it fairly.** `check_cases.py` gets a `--compare` option. It runs both the
  single agent and the team on the same subjects: the four planted scenarios and three quiet
  pairs. It then prints, for each, the right-pattern count, the number of "high confidence but
  wrong" cases, and the model calls used. The team passes if it gets at least as many right
  patterns as the single agent, and fewer or equal "high confidence but wrong" cases.
- **SC-13 — Limits hold.** No team run goes over NFR-15's caps, including the debate round.

### C.6 Build steps

**T32 — Roles and specialists**
- **Builds:** `roles.py`, the four specialists and `submit_brief`, each runnable on its own.
- **Covers:** FR-20
- **Done when:** run on its own planted scenario, each specialist's brief names its pattern. Run
  on a different scenario, it says "not my pattern".

**T33 — Coordinator, critic and the debate round**
- **Builds:** `coordinator.py`, the critic, `submit_review`, the single debate round, and the
  `single` or `team` setting in `09_investigate`.
- **Covers:** FR-20, FR-21, NFR-15, SC-13
- **Done when:** a team run on a planted scenario saves one investigation with steps from all
  the agents it used, and a test with the fake model shows the debate round can happen only once.

**T34 — Lanes on the dashboard, and the comparison**
- **Builds:** the per-agent lanes view, and `check_cases.py --compare`.
- **Covers:** FR-22, SC-12
- **Done when:** the comparison prints its table on real data, and the result is reported as it
  is, whether the team wins or not.

---

## Part D — Discovery agent

**Goal:** an agent that finds a kind of shrink our detection was never told about, writes a new
check for it, and proves the check works on history.

### D.1 Why

Everything so far explains losses that the four pattern checks already know how to find. In real
life, new tricks appear that nobody has written a rule for yet. Today they show up only as gaps
labelled `unexplained`. A discovery agent does what a good analyst does with those gaps. It looks
for what they have in common, forms a theory, writes a rule, and tests the rule. A person then
decides whether the rule joins the detection pipeline.

It is the hardest part because the agent has to plan over many steps, write queries nobody gave
it, judge its own results, and avoid fooling itself.

### D.2 The secret fifth scenario

To test discovery honestly, we plant a scenario that the agent cannot know about in advance.

- **What it is:** return fraud. One employee at one warehouse records customer returns that never
  happened. The books say stock came back, the shelf disagrees, and the next count shows a gap.
  The fake returns tend to land on products with few recent sales, which is the clue to find.
- **How it is planted:** the generator gets a `--with-hidden` option. The scenario uses its own
  random stream, so the four existing scenarios stay exactly the same (NFR-4). It is placed away
  from the other scenarios' employees and products.
- **How it stays secret:** its answer key goes to a separate file,
  `data/generated/hidden/answer_key_hidden.json`. No incident note mentions it. The upload script
  puts it in its own Volume folder, `raw/_hidden/`, which no agent tool can read (NFR-13 blocks
  Volume paths, and the read-only identity has no Volume access). Only the check scripts read it.
- **What else changes:** the existing checks (SC-1 and SC-2) are taught to read the hidden key
  too, so the new gaps count as planted rather than as false alarms. The four existing pattern
  checks should not catch return fraud, so its gaps appear in `findings` as `unexplained`. T35
  confirms that before anything is built on it.

Turning the scenario on means generating the data again and re-running the whole pipeline once.

### D.3 What the agent does

The agent works in four phases. Its instructions describe them, but it decides when to move on.

```
 1. Survey      look at the unexplained findings: where, which products, how big
       │
 2. Hypothesise write down a theory as a hypothesis ("returns by one employee, on products
       │        with few sales") using add_hypothesis
       │
 3. Test        turn the theory into a candidate check (a SQL query that returns flagged
       │        places), and score it with backtest_check
       │
 4. Refine      keep, change or drop the theory based on the score; go back to 2 or 3
       │
       ▼
    submit_findings: the best candidate checks, with their scores and an explanation
```

**A candidate check is SQL, not Python.** A check is one `SELECT` query that returns the places
it flags, as rows of `warehouse_id`, `product_id` and optionally `employee_id`, `dock_id` and a
date range. Using SQL means it passes through the same three safety layers as `run_sql`
(NFR-13). We never run code the model wrote, only queries.

**Backtesting, without cheating.** `backtest_check` runs a candidate check and compares the
places it flags with the real gaps in `gold_daily_position`. It returns:

- **precision**: the share of flagged places that really had a gap,
- **explained loss**: how much of the `unexplained` loss (in money) the flagged places cover,
- **overlap**: how many flags the existing four pattern checks already catch, since a rule that
  only finds known problems is not a discovery.

The history is split in two by date. The agent may backtest as often as it likes on the
**development window** (the first four months). The **held-out window** (the last two months) is
used only once, by `submit_findings`, for the final score. This stops the agent tuning its rule
until it fits one stretch of history by luck, which is called **overfitting**.

**A notebook, so a long run does not forget.** A discovery run may take 30 or more rounds, which
is more than the conversation can hold comfortably. So the agent keeps a notebook in Supabase:
each hypothesis, each candidate check and its score. Every 8 rounds, the loop replaces the older
part of the conversation with a short summary the agent writes, plus the notebook contents. This
is called **context compaction**: squeezing the history into a summary so the model keeps the
important parts without running out of room.

### D.4 Requirements

- **FR-23 — Discovery run.** Started by hand with `uv run python -m shrink.agent.discover`, or as
  a weekly Databricks Job. It runs the phases in D.3 and ends with `submit_findings`.
- **FR-24 — Tools.** The agent gets `describe_tables`, `run_sql`, `add_hypothesis`,
  `update_hypothesis` (status `open`, `supported` or `rejected`, with a reason), `backtest_check`
  and `submit_findings`. It does not get the answer key, hidden or otherwise.
- **FR-25 — A person decides.** `submit_findings` saves each candidate check as `proposed`. On
  the dashboard, a person can mark it `accepted` or `rejected` with a note. This is
  **human-in-the-loop**: the agent proposes and a human approves. Accepting a check does not
  change detection by itself. A person adds it to `04_detection` later, in its own normal step.
- **FR-26 — Show the thinking.** A **Discovery** tab shows the run's hypotheses as cards (theory,
  status, best score), the candidate checks with their queries and backtest numbers, and the
  usual step timeline.
- **NFR-16 — Discovery limits.** At most 40 rounds, 60 `run_sql` calls, 20 `backtest_check`
  calls, 150 model calls and 30 minutes per run. A compaction every 8 rounds. Runs are weekly or
  by hand, never daily.

### D.5 Where it runs

```
src/shrink/agent/discovery/
├── tools.py       add_hypothesis, update_hypothesis, backtest_check, submit_findings
├── backtest.py    scoring a candidate check against gaps, with the two date windows
├── compact.py     the summary-every-8-rounds step
└── discover.py    the instructions, phases and limits, using the shared loop.py
```

New Supabase tables (migration `0003`):

- **`hypotheses`**: `hypothesis_id`, `run_id`, `text`, `status`, `reason`, `created_at`.
- **`candidate_checks`**: `check_id`, `run_id`, `hypothesis_id`, `name`, `sql`, the
  development-window scores, the held-out scores, `status` (`proposed`, `accepted` or
  `rejected`), `review_note`, `reviewed_at`.

The API gets `GET /discoveries/{run_id}` and `POST /candidate-checks/{id}/review`. That second
route is the first one that writes. It only changes a check's status and note, never any shrink
data.

### D.6 How we will know it works

- **SC-14 — It finds the secret scenario.** `uv run python -m shrink.agent.check_discovery` reads
  the hidden answer key and passes if at least one proposed check, on the held-out window, flags
  the hidden scenario's warehouse and employee, has precision of at least 70 percent, and covers
  at least half of the hidden scenario's lost money.
- **SC-15 — It does not just rediscover old rules.** That same check overlaps with the four
  existing pattern checks on fewer than 20 percent of its flags.
- **SC-16 — It is honest when there is nothing to find.** Run on data generated without
  `--with-hidden`, the agent proposes no check with held-out precision above 70 percent, or says
  it found nothing new.

### D.7 Build steps

**T35 — The secret fifth scenario**
- **Builds:** the `--with-hidden` option, the return-fraud scenario, the hidden answer key, the
  upload to `raw/_hidden/`, and SC-1 and SC-2 checks that read it.
- **Covers:** D.2
- **You do:** regenerate the data with `--with-hidden` and re-run the pipeline once.
- **Done when:** the existing SC-1 and SC-2 checks still pass, the four old scenarios are
  unchanged, and the hidden scenario's gaps appear in `findings` as `unexplained`.

**T36 — Backtesting**
- **Builds:** `backtest.py` with the two date windows and the three scores.
- **Covers:** FR-24
- **Done when:** tests show a hand-written perfect check scores 100 percent precision on a small
  made-up example, and a check that only repeats an existing pattern scores high overlap.

**T37 — Hypotheses, candidate checks and the discovery loop**
- **Builds:** migration `0003`, the discovery tools, `compact.py` and `discover.py`.
- **Covers:** FR-23, FR-24, NFR-16
- **Done when:** a real run finishes inside its limits, saves at least one hypothesis and one
  candidate check, and its steps show at least one compaction.

**T38 — Discovery tab and human review**
- **Builds:** the Discovery tab, the review buttons, and the two API routes.
- **Covers:** FR-25, FR-26
- **Done when:** a proposed check can be accepted or rejected on the dashboard, and the status
  and note are saved in Supabase.

**T39 — Marking discovery**
- **Builds:** `check_discovery.py`, covering SC-14, SC-15 and SC-16.
- **Covers:** SC-14, SC-15, SC-16
- **Done when:** the script prints PASS or FAIL for each check on real data, and the result is
  reported as it is.

---

## Appendix — All IDs and build steps

### Requirements

| ID | Part | Short name |
|---|---|---|
| NFR-7 | all | agents only read the shrink data |
| NFR-8 | all | hard limits, always |
| NFR-9 | all | same model, no new account |
| NFR-10 | all | tested loop |
| NFR-11 | all | watch the model budget |
| FR-14 | A | investigate a subject |
| FR-15 | A | batch trigger |
| FR-16 | A | live trigger |
| FR-17 | A | show the work |
| NFR-12 | A | fixed queries only |
| FR-18 | B | `run_sql` tool |
| FR-19 | B | `describe_tables` tool |
| NFR-13 | B | SQL safety, in three layers |
| NFR-14 | B | `run_sql` in batch only |
| FR-20 | C | team investigation |
| FR-21 | C | one debate round at most |
| FR-22 | C | show who did what |
| NFR-15 | C | team limits |
| FR-23 | D | discovery run |
| FR-24 | D | discovery tools |
| FR-25 | D | a person decides |
| FR-26 | D | show the thinking |
| NFR-16 | D | discovery limits |

### Success checks

| ID | Part | Passes when |
|---|---|---|
| SC-7 | A | right pattern for at least 3 of the 4 planted scenarios |
| SC-8 | A | no investigation goes over its limits |
| SC-9 | A | first live step on screen within 15 s, case file within 2 min |
| SC-10 | A | `unknown` or `low` confidence on a quiet pair |
| SC-11 | B | harmful SQL refused; a real question answered with `run_sql` |
| SC-12 | C | team at least as accurate as the single agent, and no more confidently wrong |
| SC-13 | C | no team run goes over its limits |
| SC-14 | D | finds the secret scenario on the held-out window |
| SC-15 | D | under 20 percent overlap with the existing checks |
| SC-16 | D | proposes nothing convincing when there is nothing to find |

### Build steps, in order

| Step | Part | What it builds |
|---|---|---|
| T24 | A | agent loop with tool calling |
| T25 | A | tools and the two recent tables |
| T26 | A | saving runs, and the batch trigger |
| T27 | A | live trigger |
| T28 | A | API and dashboard timeline |
| T29 | A | marking it against the answer key |
| T30 | B | read-only identity and the SQL check |
| T31 | B | the `run_sql` tool |
| T32 | C | roles and specialists |
| T33 | C | coordinator, critic and the debate round |
| T34 | C | lanes on the dashboard, and the comparison |
| T35 | D | the secret fifth scenario |
| T36 | D | backtesting |
| T37 | D | hypotheses, candidate checks and the discovery loop |
| T38 | D | Discovery tab and human review |
| T39 | D | marking discovery |

Parts C and D can swap places. If D goes first, renumber its steps to follow T31.

---

## Not in scope, for any part

- Any agent that changes shrink data or acts in the world: adjusting stock, closing findings,
  emailing someone. The only write an agent's work can lead to is a person accepting or rejecting
  a candidate check (FR-25).
- Running Python code written by the model. Model-written queries are allowed only in Part B and
  Part D, and only under NFR-13.
- Starting an investigation or discovery run from a dashboard button. This would be a small later
  step.
- Pushing updates to the browser instantly (Supabase Realtime). Polling every 2 seconds is enough
  here, and adds no new moving part.
