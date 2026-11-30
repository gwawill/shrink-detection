# Spec — Agentic AI for Shrink Detection

This file adds agentic AI to the PoC. It has eight agents in four parts, each built in its
simplest working form. It says what each part does, where it runs, what it may touch, how users
watch it work, and how we will know it works.

It follows the same rules as `spec.md`. Requirement IDs (`FR-…`, `NFR-…`, `SC-…`) carry on from
where that file stops, and the build steps carry on from `tasks.md` (which ends at T23).

Nothing in this file is built yet. Today every part of the PoC is a fixed pipeline. Even the
question box (FR-11) works in a single pass: it fetches sources once, asks Llama once, and is
done.

---

## Contents

- [0. Overview](#0-overview)
- [1. Shared foundation](#1-shared-foundation)
- [2. Part A — Investigator](#2-part-a--investigator)
- [3. Part B — SQL tool](#3-part-b--sql-tool)
- [4. Part C — Investigation team](#4-part-c--investigation-team)
- [5. Part D — Discovery agent](#5-part-d--discovery-agent)
- [6. How we will know it works](#6-how-we-will-know-it-works)
- [7. Build steps](#7-build-steps)
- [8. Kept small on purpose](#8-kept-small-on-purpose)
- [9. Part E — Agent results on every row](#9-part-e--agent-results-on-every-row)
- [10. Part F — Discovery for managers](#10-part-f--discovery-for-managers)

---

## 0. Overview

### 0.1 What an agent is

An **agent** is a language model that works in a loop. It is given a set of **tools**. Each tool
is a small piece of our code that the model may ask us to run. In each round, the model either
asks for a tool, such as "show me the stock events for P104 at W2, grouped by shift", or says it
is finished. Our code runs the tool, hands back the result, and asks again. The model decides
what to look at next, based on what it has just seen.

That suits shrink, because finding a cause is detective work. One clue points to the next. The
current question box cannot follow a trail, because it picks its sources before the model has
seen anything.

### 0.2 The eight agents

| Part | Agent | What it does |
|---|---|---|
| A | investigator | explains one alert, risk score or finding, and writes a case file |
| C | coordinator | splits a case between specialists, runs the debate, writes the final case |
| C | theft specialist | checks for expensive products going missing, mostly at night |
| C | write-offs specialist | checks for one employee making many suspicious adjustments |
| C | transfers specialist | checks for stock lost between two warehouses |
| C | receiving specialist | checks for deliveries over-recorded at one dock |
| C | critic | challenges the specialists' conclusions, re-checking claims with tools |
| D | explorer | hunts for a kind of shrink the detection does not know, and tests a rule for it |

Part B adds no agent. It adds one tool, `run_sql`, which the batch agents in A, C and D can use.

All eight agents run on the same loop code (section 1). They differ only in their instructions,
their tools and their limits. We write that loop ourselves rather than use a framework. The team
in Part C has the same shape as a CrewAI "hierarchical crew", where a manager agent hands tasks
to role agents. Building it by hand shows exactly how agents pass work to each other.

### 0.3 Build order

```
 Part A  Investigator         the foundation: loop, tools, saved steps, timeline screen
   │
   ▼
 Part B  SQL tool             agents write their own read-only SQL
   │
   ▼
 Part C  Investigation team   coordinator + 4 specialists + critic, with one debate round
   │
   ▼
 Part D  Discovery agent      finds a secret planted scenario and proves a rule for it
```

Each part starts only once the one before it works. If a layer breaks, we then know which one it
is.

---

## 1. Shared foundation

These pieces are built in Part A and reused by every later part.

### 1.1 Code

```
src/shrink/agent/
├── client.py         chat with tools: sends a whole conversation, gets text or tool calls
├── loop.py           runs any agent with given instructions, tools and limits
├── store.py          saves runs, steps and results to Supabase as they happen
├── fake.py           a stand-in model that plays back scripted replies, for tests
├── tools.py          Part A's fixed tools
├── investigate.py    Part A: the investigator
├── batch.py          Part A: the daily batch trigger
├── watch.py          Part A: the live trigger
├── sql.py            Part B: run_sql and its safety check
├── team.py           Part C: the six team roles and how they work together
├── backtest.py       Part D: scoring a candidate rule against history
├── discover.py       Part D: the explorer
└── check_agents.py   section 6: marks every part against the answer key
```

**The chat client.** It sends the conversation and the list of tools to Llama 3.3 70B on
Databricks. It gets back either text or **tool calls**, which are requests to run a named tool
with given values. The current `DatabricksChat` in `src/shrink/rag/llm.py` sends only one system
message and one user message, so it cannot do this. The new client posts to the endpoint's
`/invocations` address through the `databricks-sdk` login we already use, so no new package or
account is needed.

**The loop.** It repeats "ask the model, run the tools it asked for, add the results" until the
agent calls its finishing tool or hits a limit:

```
start: instructions + the task + the list of tools
  │
  ▼
┌─► ask Llama ──► reply asks for tools? ──yes──► check the values, run each tool,
│                        │                       save a step per call, add the results
│                        │                       to the conversation ───────────────┐
│                        no                                                         │
│                        ▼                                                          │
│                reply is the finishing tool? ──yes──► save the result, finished    │
│                        │                                                          │
│                        no (plain text) ──► remind it once to use a tool; a        │
│                                            second time means unfinished           │
│                                                                                   │
└──── limits left? (rounds, tool calls, model calls, time) ◄────────────────────────┘
          │ no
          ▼
     ask once more for the finishing tool and nothing else; save what comes back,
     unfinished
```

**The finish line is a tool.** Every agent ends by calling a finishing tool, such as
`submit_case` or `submit_brief`. The tool's arguments are the result's fields. That gives us
results in a fixed shape every time, instead of having to pull them out of free text.

**Every tool asks for a reason.** Each tool has a required `reason` argument: one sentence
saying why the agent wants it, such as "checking whether the losses cluster on the night shift".
That sentence is what the timeline shows. It is the reason the model writes down, not its
private reasoning.

**Errors do not end the run.** If a tool fails or gets a bad value, the error text is saved as a
step and handed back to the model, so it can try something else. Only a failure of the model
call itself (after one retry) or of Supabase ends the run as `failed`.

**If Llama cannot call tools.** The first build step checks that tool calling really works on
Free Edition. If it does not, the fallback is to ask the model to reply with a small JSON object
naming the tool and its values, and to parse that ourselves. Everything else stays the same.

### 1.2 Supabase tables

Migration `0002` creates all four tables at once.

**`agent_runs`**, one row per run of any agent or team:

| Column | Meaning |
|---|---|
| `run_id` | number, primary key |
| `kind` | `investigation`, `team_investigation` or `discovery` |
| `trigger` | `batch`, `live` or `manual` |
| `subject_type`, `subject_id` | what is being investigated: `alert`, `risk_score` or `finding`, and its id (`W3:P153` for a risk score); empty for discovery |
| `status` | `running`, `finished`, `unfinished` (hit a limit first) or `failed` (an error stopped it) |
| `rounds`, `model_calls`, `tool_calls` | how much it used |
| `stop_reason` | why it stopped, in plain words, such as "round limit (8)" |
| `error` | the error text, when `failed` |
| `started_at`, `finished_at` | when it ran |

**`agent_steps`**, one row per step, saved the moment it happens:

| Column | Meaning |
|---|---|
| `step_id` | number, primary key |
| `run_id` | which run it belongs to |
| `agent` | which of the eight agents took the step |
| `round` | which round of that agent's loop |
| `kind` | `tool_call`, `result`, `reminder` or `error` |
| `tool_name`, `arguments` | what was asked for (arguments as JSON) |
| `reason` | the agent's one-sentence reason |
| `result_summary`, `result_rows` | a short version of what came back, and how many rows |
| `created_at` | when it happened |

**`investigations`**, one case file per investigation run (Parts A and C): `run_id`,
`warehouse_id`, `product_id`, `likely_cause`, `pattern`, `confidence`, `confidence_reason`,
`next_action`, `evidence` (JSON), and `objections_answered` (Part C only).

**`candidate_checks`**, one proposed rule per row (Part D): `check_id`, `run_id`, `name`,
`hypothesis` (the theory in plain words), `sql`, and the backtest scores for both date windows
(section 5.3).

### 1.3 API and the timeline screen

The API (FR-12) gets three routes that work for every kind of run:

- `GET /runs`, filtered by `kind` and `status`.
- `GET /runs/{run_id}`, the run with its result (case file or candidate checks) and all its steps.
- `GET /runs/{run_id}/steps?after={step_id}`, only the steps newer than the one given.

The dashboard (FR-13) gets one new **Agents** tab, which also works for every kind of run:

- A list of recent runs, showing their kind, subject, status and when they ran.
- Opening a run shows its result on top: a case file, or a table of candidate checks with their
  scores. The timeline of steps sits underneath. Each line names the agent and says what it did
  and why, for example "theft specialist, round 2: checked events at W3 by shift, because losses
  may cluster at night. 41 of 47 missing units were on the night shift." A line can be expanded
  to show the tool's values and result. A SQL query is shown in a code box.
- While a run is `running`, the screen asks for new steps every 2 seconds and shows a "still
  working…" line at the bottom. That is called **polling**: asking again and again, rather than
  being told. It stops once the status changes.

### 1.4 Rules for every part

- **NFR-7 — Agents only read the shrink data.** No agent tool changes stock, findings, scores or
  alerts, or sends anything outside the system. Agents write only their own runs, steps and
  results.
- **NFR-8 — Hard limits, always.** Every agent has caps on rounds, tool calls, model calls and
  time (table below). Each tool result is cut to 20 rows (50 for `run_sql`) and about 1,500
  characters before the model sees it. A run that hits a cap stops and is saved as `unfinished`.
- **NFR-9 — Same model, no new account.** Every agent uses Llama 3.3 70B on Databricks, through
  the same login as the question box (NFR-3). No new service, key or cost.
- **NFR-10 — Tested loop.** The loop, the limits, the value checks and the result parsing are
  tested locally with the fake model (NFR-6).
- **NFR-11 — Watch the model budget.** Free Edition's hosted models have usage caps whose exact
  size we do not know yet. The first build step measures them, and the limits below are lowered
  if needed. Every run records its `model_calls`.
  *Measured in T24:* 20 small calls sent back to back were all answered, none refused (median
  0.6 s, slowest 5.5 s). So the cap is above 20 calls a minute; we did not push further. Tool
  calling, and forcing the model to call one named tool, both work on Free Edition, so the JSON
  fallback is not needed.
- **NFR-12 — Fixed queries, except `run_sql`.** Every tool except `run_sql` is a fixed query
  written by us. The model fills in only the values, such as a warehouse id or a number of days.
  Values are checked before the query runs, for example `W` followed by digits, or days from 1 to
  30. `run_sql` follows its own rules instead (NFR-13).

| Agent | Rounds | Tool calls | Model calls | Time |
|---|---|---|---|---|
| investigator | 8 | 12 | 10 | 2 min |
| each specialist | 6 | 8 | 7 | 2 min |
| critic | 4 | 6 | 5 | 2 min |
| coordinator | 6 | 6 | 7 | — |
| whole team run | — | — | 40 | 10 min |
| explorer | 20 | 45 | 25 | 20 min |

---

## 2. Part A — Investigator

**Goal:** one agent that explains a live alert or a risk score, and writes a short case file a
loss-prevention analyst can act on.

### 2.1 Why

The pattern checks (FR-8) already label every finding and give it a one-line `evidence` text.
So the investigator is not mainly there to re-explain findings. Its real value is in two places
that today come with **no explanation at all**:

- **Live alerts** (FR-10). An alert today says only "event X at W3 for P153, risk 0.82". Nobody
  is told why.
- **Risk scores** (FR-9). The model ranks a pair as risky, but the dashboard cannot say what is
  driving it.

For those, the investigator pulls the threads together: the related findings, the recent stock
gaps, the recent events by shift, employee and dock, and the incident notes.

### 2.2 The case file

Each investigation ends with `submit_case`, which holds:

- **Likely cause.** Two to four plain sentences.
- **Pattern.** One of the four FR-8 patterns, `expensive_products`, `employee_writeoffs`,
  `transfer_mismatch` or `one_dock`, or `unknown`.
- **Confidence.** `low`, `medium` or `high`, with one sentence saying why.
- **Evidence.** A list of claims, each citing the steps it came from, like `[step 3]`.
- **Next action.** One concrete thing a person should do, for example "recount P153 at W3 after
  the next night shift".

### 2.3 Requirements

- **FR-14 — Investigate a subject.** Given one subject (an alert, a risk score or a finding),
  the investigator runs the loop and saves a run, its steps and a case file.
- **FR-15 — Batch trigger.** After each daily publish, up to 10 subjects are investigated: the
  top 5 risk scores, then every finding that is not at product level (warehouse, employee, route
  and dock findings, 4 today). A subject with a `finished` investigation from the last 7 days is
  skipped.
- **FR-16 — Live trigger.** Every new row in `alerts` gets its own investigation within about 15
  seconds. To protect the model budget, the watcher starts at most 5 live investigations per
  hour, and leaves any extra alerts uninvestigated.
- **FR-17 — Show the work.** Every run appears on the Agents tab, with its timeline growing while
  it works (section 1.3).

### 2.4 Tools

All of these tools read Supabase. None of them touch Databricks compute, so a live
investigation never has to wake a Databricks cluster. Only the Llama endpoint is called.

| Tool | What it returns | Reads |
|---|---|---|
| `list_findings` | findings filtered by warehouse, product, employee, dock or pattern | `findings` |
| `get_risk_scores` | risk scores for a warehouse or product, with their ranks | `risk_scores` |
| `stock_gaps` | daily expected, counted and gap for one warehouse and product, last 1 to 30 days | `recent_positions` (new) |
| `event_breakdown` | event counts and units for a warehouse (optionally one product and event type), grouped by `shift`, `employee_id`, `dock_id`, `event_type` or `date` | `recent_events` (new) |
| `search_notes` | the 5 closest incident notes and procedures to a short query | `rag_chunks`, the same search as FR-11 |
| `submit_case` | ends the investigation with the case file | (writes `investigations`) |

`event_breakdown` returns totals per group, not raw events. The model never has to read hundreds
of rows to see that most losses happen at night.

There is no tool for reading the subject itself: its row is part of the task the investigator is
given, which saves a round. Every result starts with a label such as `[step 3]`, and
`submit_case` refuses a case whose evidence cites a step that never happened.

**Two new small tables, published daily.** Supabase does not hold event-level history today. The
big history stays in Databricks by design (plan section 4). The investigator needs a recent slice
of it, so `06_publish` copies two small tables across, in the same transaction as the findings
and risk scores:

- **`recent_positions`** holds the last 30 days of `gold_daily_position`: warehouse, product,
  date, expected, counted, and the gap in units and money. That is about 5 × 200 × 30 = 30,000
  rows.
- **`recent_events`** holds the last 30 days of Silver events, leaving out `sold` events. Sales
  are 80 percent of all events and say little about shrink. That leaves roughly 15,000 rows,
  with the same columns as Silver.

"The last 30 days" means the 30 days up to the newest event in Silver, not up to today. The fake
history ends in mid-2025, while live events arrive with today's date.

**Three new alert columns.** An alert row today has no employee, shift or dock, so the
investigator could not follow those threads from a live alert. The live consumer already has
them from the event, so it adds `employee_id`, `shift` and `dock_id` to each alert row it writes.

### 2.5 Where it runs

- **Batch** runs as a new notebook, `databricks/09_investigate.py`. It is the last task of the
  `shrink-daily` Job, after `08_build_index`, so the search index is fresh before the
  investigator searches it. It can also be run on the PC with `uv run python -m
  shrink.agent.batch`.
- **Live** runs on the PC as `uv run python -m shrink.agent.watch`. Every 5 seconds it looks for
  alerts that have no investigation yet. It is deliberately **not** inside the Kafka consumer.
  An investigation takes tens of seconds, and putting it in the consumer would hold up scoring
  and break the 5-second goal (SC-4).

Both triggers call the same `investigate()` function. The investigation does not care what
started it.

---

## 3. Part B — SQL tool

**Goal:** one extra tool that lets agents write their own read-only SQL against the Databricks
tables, read the error when a query fails, fix it, and try again.

### 3.1 Why

Part A's fixed tools only answer the questions we thought of in advance, and they see only the
last 30 days. The specialists, the critic and the explorer need to ask questions nobody
prepared, over the whole history. For example: "which employees record returns on products that
had no sales that week?". The only general way to do that is to let the agent write the query
itself.

This is called **text-to-SQL**: the model turns a question into a SQL query. When a query fails,
the error message goes back to the model so it can correct itself. That is a small loop inside
the bigger one, and models are usually good at it.

### 3.2 Requirements

- **FR-18 — `run_sql` and `describe_tables`.** `run_sql` takes one SQL query and a reason. It
  runs the query on a Databricks **SQL warehouse** and returns at most 50 rows, the column names
  and the total row count. (A SQL warehouse is Databricks' compute for running SQL; Free Edition
  includes a small serverless one.) Errors come back as text, so the agent can fix its query.
  `describe_tables` returns the allowed tables with their columns and a one-line meaning for
  each, so the agent knows what it can query without guessing.
- **NFR-13 — SQL safety.**
  1. **Check before running.** The query is parsed with `sqlglot`, a Python library that reads
     SQL and turns it into a structure we can inspect. It must be exactly one `SELECT` statement.
     Every table it mentions must be on the allow-list below. It may not call functions that read
     files, such as `read_files`, or mention a `/Volumes/` path.
  2. **Caps.** A `LIMIT 50` is added if the query has none. Each query may run for at most 30
     seconds. Each agent's tool-call limit (section 1.4) also caps how many queries it can run.
  3. **A read-only login, if easy.** If Free Edition lets us create a separate identity that
     has only `SELECT` permission on the allowed tables, `run_sql` uses it, as a second wall
     behind the check. If it does not, we rely on the check and the caps, and write that down.
- **NFR-14 — Batch only.** `run_sql` is given only to batch runs: the batch investigator, the
  team and the explorer. Live investigations do not get it, because waking a sleeping SQL
  warehouse can take longer than the 15-second live goal. The one exception is the explorer
  started from the dashboard (Part F, NFR-16): it is a long background run like a batch, not a
  live one.

### 3.3 Allowed tables

| Table | One row is… |
|---|---|
| `silver_stock_events` | one cleaned stock event (history and live) |
| `gold_daily_position` | one warehouse + product + day: expected, counted, gap |
| `gold_shrink_findings` | one finding |
| `gold_risk_scores` | one risk score |
| `bronze_products`, `bronze_warehouses`, `bronze_employees` | reference data: prices, names, roles |

All of them live in `workspace.shrink_poc`. `silver_quarantine`, the Bronze event tables, and
everything in the Volume (including both answer keys) are left off on purpose.

`run_sql` calls the SQL warehouse through the **Statement Execution API**: Databricks' web
address for running a SQL query and getting the rows back. It is reachable through
`databricks-sdk`, so no new package is needed beyond `sqlglot`.

---

## 4. Part C — Investigation team

**Goal:** a team of six agents that splits an investigation between specialists, has their
conclusions challenged, lets them answer back once, and only then writes the case.

### 4.1 Why

A single agent tends to settle on the first explanation that fits. A team can check every kind
of loss separately, and a critic can catch cases where the evidence is weaker than the case
claims. The debate round is what makes it a real team rather than six agents working side by
side: specialists have to defend their work.

There is a cost, because a team makes several times more model calls than one agent. Whether it
is actually better is an open question, and SC-12 answers it honestly. "The investigator alone
was just as good" is a valid result.

### 4.2 How the team works

```
                     ┌──────────────┐
  subject ─────────► │ coordinator  │  1. reads the subject, picks which specialists
                     └──────┬───────┘     to ask (1 to 4), and why
             ┌───────────┬──┴────────┬────────────┐
             ▼           ▼           ▼            ▼
         ┌───────┐  ┌──────────┐ ┌──────────┐ ┌──────────┐
         │ theft │  │writeoffs │ │transfers │ │receiving │  2. each investigates its own
         └───┬───┘  └────┬─────┘ └────┬─────┘ └────┬─────┘     kind of loss; submit_brief
             └───────────┴─────┬──────┴────────────┘
                               ▼
                         ┌──────────┐
                         │  critic  │  3. reads all briefs, re-checks claims with tools;
                         └────┬─────┘     submit_review lists objections
                              ▼
                     ┌──────────────┐
                     │ coordinator  │  4. debate round: sends each objection to the
                     └──────┬───────┘     specialist concerned, once
                            ▼
                     specialist replies (up to 3 rounds), with an updated submit_brief
                            ▼
                     ┌──────────────┐
                     │ coordinator  │  5. weighs briefs, objections and replies;
                     └──────────────┘     submit_case
```

- **The coordinator** has no data tools. It has `ask_specialists` (which specialists, and why),
  `send_objection` (for the debate round) and `submit_case`. Making it rely on the others keeps
  its job clear: plan, referee and decide.
- **Each specialist** is an expert in one kind of loss, matching one FR-8 pattern. It gets Part
  A's tools plus `run_sql`. It ends with `submit_brief`, which holds a claim ("this is / is not
  night theft"), evidence citing steps, and a confidence.
- **The critic** gets all briefs, plus `stock_gaps`, `event_breakdown` and `run_sql`, so it can
  re-check a claim rather than just argue with it. It ends with `submit_review`, which lists
  objections, each naming the specialist it is aimed at. An example: "theft: the night-shift
  share is 55 percent, which is barely above the normal 33 percent".
- **The final case** has the same fields as Part A's (section 2.2), plus `objections_answered`,
  which says how each objection was settled. Because the shape is the same, the Agents tab and
  the marking script work for both without changes.

The agents run one after another, not at the same time. That keeps the code simple and stays
inside the model budget.

### 4.3 Requirements

- **FR-19 — Team investigation.** `09_investigate` gets a setting, `single` or `team`. With
  `team`, batch subjects are investigated by the team in the order shown in 4.2. The result is
  saved as one run of kind `team_investigation`, with every agent's steps in it, told apart by
  the `agent` column. Live alerts always use the single investigator, because the team is too
  slow for the 15-second goal.
- **FR-20 — Exactly one debate round.** If the critic raises objections, the coordinator sends
  each one to the specialist concerned, once. The specialist may investigate again (up to 3
  rounds) and reply with an updated brief. Then the coordinator must write the case. No second
  round is allowed. That stops agents arguing in circles, which is a common failure in
  multi-agent systems. If the critic raises no objections, the debate round is skipped.

---

## 5. Part D — Discovery agent

**Goal:** an agent that finds a kind of shrink our detection was never told about, writes a rule
for it, and proves the rule works on history it has not seen.

### 5.1 Why

Everything else explains losses that the four pattern checks already know how to find. In real
life, new tricks appear that nobody has written a rule for yet. Today they would show up only as
gaps that the pattern checks cannot explain. The explorer does what a good analyst does with
those gaps. It looks for what they have in common, forms a theory, writes a rule, and tests the
rule. A person then reads the result and decides whether the rule should join detection, in a
normal step of its own.

### 5.2 The secret fifth scenario

To test discovery honestly, we plant a scenario that the explorer cannot know about in advance.

- **What it is (since T54):** truck over-loading. One loader at one warehouse works with an
  outside driver. When this loader prepares an outgoing shipment, they put a few extra units on
  the truck but record only the ordered quantity. The books say 20 left, but 24 really did, so
  the next count shows a gap. The clue to find: products shipped by this one loader keep coming
  up short at the next count, the same products shipped by colleagues do not, and the gaps grow
  with how much this loader ships. None of the four detection patterns watches outgoing
  shipments.
- **Before T54** the scenario was return fraud (an employee recording customer returns that
  never happened). It was replaced because a warehouse employee gains nothing from fake returns
  alone, so the story had no motive.
- **How it is planted:** the generator gets a `--with-hidden` option. The scenario uses its own
  random stream, so the four existing scenarios stay exactly the same (NFR-4). It is placed away
  from the other scenarios' employees and products.
- **How it stays secret:** its answer key goes to a separate file,
  `data/generated/hidden/answer_key_hidden.json`. No incident note mentions it. The upload script
  puts it in its own Volume folder, `raw/_hidden/`, which no agent tool can read, because NFR-13
  blocks Volume paths. Only the checks read it.
- **What else changes:** the existing SC-1 and SC-2 checks also read the hidden key, so the new
  gaps count as planted rather than as false alarms. The four pattern checks should not catch
  the hidden scenario, so its gaps should appear in `findings` labelled `unexplained`. The first Part D
  step confirms that before anything is built on it.

Turning the scenario on means generating the data again and re-running the whole pipeline once.

### 5.3 How the explorer works

Its instructions describe four phases, but the explorer decides when to move on:

```
 1. Survey      look at the unexplained findings: where, which products, how big
       │
 2. Theorise    write down a theory ("returns by one employee, on products with few sales")
       │
 3. Test        turn the theory into a candidate rule (a SQL query that returns flagged
       │        places), and score it with backtest_check
       │
 4. Refine      keep, change or drop the theory based on the score; go back to 2 or 3
       │
       ▼
    submit_findings: its best candidate rules, with their theories and scores
```

**A candidate rule is SQL, not Python.** A rule is one `SELECT` query that returns the places it
flags, as rows of `warehouse_id` and `product_id`, and optionally `employee_id`. Using SQL means
the rule goes through the same safety check as `run_sql` (NFR-13). We never run code the model
wrote, only queries.

**Backtesting, without cheating.** `backtest_check` runs a candidate rule and compares the places
it flags with the real gaps in `gold_daily_position`. It returns three numbers:

- **Precision** is the share of flagged places that really had a gap.
- **Explained loss** is how much of the unexplained loss, in money, the flagged places cover.
- **Overlap** is how many flags the four existing pattern checks already catch. A rule that only
  finds known problems is not a discovery.

The history is split in two by date. The explorer may backtest as often as it likes on the
**development window**, the first four months. The **held-out window**, the last two months, is
scored only once, by `submit_findings`, for the final result. This stops the explorer from tuning
its rule until it fits one stretch of history by luck, which is called **overfitting**.

### 5.4 Requirements

- **FR-21 — Discovery run.** Started by hand with `uv run python -m shrink.agent.discover`. The
  explorer gets `describe_tables`, `run_sql`, `backtest_check` and `submit_findings`. It never
  gets either answer key. `submit_findings` saves each candidate rule in `candidate_checks`,
  with its theory and its scores for both windows.
- **FR-22 — Show the result.** On the Agents tab, a discovery run shows its candidate rules as a
  table (name, theory, scores) above the usual timeline. The rules are read-only. There is no
  accept or reject button; a person reads them and decides outside the app.

---

## 6. How we will know it works

Our fake data has known causes planted in it (FR-2), so we can mark the agents' work against the
answer keys. One script does all the marking: `uv run python -m shrink.agent.check_agents`. It
prints PASS or FAIL for each check below.

Each planted scenario maps to one pattern:

| Planted scenario (answer key) | Pattern the case should name |
|---|---|
| `night_theft` | `expensive_products` |
| `fraudulent_adjustments` | `employee_writeoffs` |
| `transfer_leakage` | `transfer_mismatch` |
| `receiving_errors` | `one_dock` |

- **SC-7 — The investigator finds the planted causes.** On one subject from each planted
  scenario, at least 3 of the 4 case files name the right pattern, and every case cites at least
  one real step.
- **SC-8 — Every agent stays inside its limits.** No run in the marking or in a week of daily
  runs goes over the limits in section 1.4.
- **SC-9 — Users can watch a live run.** After sending a live event that raises an alert, its
  first step appears on the Agents tab within 15 seconds, and the case file within 2 minutes.
- **SC-10 — The investigator is honest when stuck.** For a quiet warehouse and product pair with
  no planted cause, the case says `unknown` or gives `low` confidence.
- **SC-11 — SQL is safe and useful.** A test suite of harmful queries is refused before running:
  `DROP`, `UPDATE`, two statements in one, a table not on the list, `read_files`, and a
  `/Volumes/` path. Separately, an agent asked "which warehouse lost the most money in May?"
  reaches the right answer with `run_sql`.
- **SC-12 — The team is compared fairly.** The single investigator and the team both run on the
  same subjects: the four planted scenarios and three quiet pairs. The script prints the right
  pattern count, the "high confidence but wrong" count, and the model calls for each. The team
  passes if it gets at least as many right, and no more confidently wrong. The result is
  reported as it is, whether the team wins or not.
- **SC-13 — The debate happens, once.** In the team runs where the critic raised objections,
  every objection gets exactly one reply, and none gets a second.
- **SC-14 — The explorer finds the secret scenario.** At least one candidate rule, on the
  held-out window, flags the hidden scenario's warehouse and employee. It must also have
  precision of at least 70 percent, and cover at least half of the hidden scenario's lost money.
- **SC-15 — The explorer finds something new.** That same rule overlaps with the four existing
  pattern checks on fewer than 20 percent of its flags.

---

## 7. Build steps

These carry on from `tasks.md`. Each one is one step and one commit, done in order.

### T24 — Agent loop with tool calling
- **Builds:** `client.py`, `loop.py` and `fake.py`, with one throwaway tool.
- **Covers:** NFR-8, NFR-9, NFR-10, NFR-11
- **Done when:** tests with the fake model show the loop stops on its finishing tool, on each
  limit, and after a second plain-text reply. One real call to Llama on Databricks makes a tool
  call and gets its result back, and we write down the usage caps we observed. If the real call
  cannot use tools, we stop and switch to the JSON fallback (section 1.1) before going on.

### T25 — Investigator and its daily run
- **Builds:** migration `0002`, `store.py`, `tools.py` with the value checks, `investigate.py`,
  `batch.py`, `databricks/09_investigate.py`, and `06_publish` copying `recent_positions` and
  `recent_events`.
- **Covers:** FR-14, FR-15, NFR-7, NFR-12
- **You do:** add `09_investigate` as the last task of `shrink-daily`, after `08_build_index`.
- **Done when:** tests show bad values are refused before any query runs. A scheduled run ends
  with `09_investigate` green and at most 10 new investigations, each with a case file and its
  steps saved. A second run the same day starts none.

### T26 — Live trigger
- **Builds:** `watch.py`, and the three new alert columns written by the live consumer.
- **Covers:** FR-16
- **Done when:** sending a live event that raises an alert starts an investigation within 15
  seconds, and a test shows the watcher stops at 5 live investigations an hour.

### T27 — Agents tab and API
- **Builds:** the three `/runs` routes, and the Agents tab with the run list, result view,
  timeline and polling.
- **Covers:** FR-17, SC-9
- **Done when:** API tests pass, and watching a live investigation on the Agents tab shows its
  steps appear one by one, then the case file.

### T28 — SQL tool
- **Builds:** `sql.py` with the `sqlglot` check, the caps, the Statement Execution API call and
  `describe_tables`; `run_sql` added to the batch investigator's tools. If Free Edition allows
  it, also a README section on creating the read-only identity.
- **Covers:** FR-18, NFR-13, NFR-14
- **You do:** create the read-only identity and its token, if T28 finds Free Edition allows it.
- **Done when:** the SC-11 harmful-query tests are refused, and a real run answers the SC-11
  question correctly, with every query it tried shown in its steps.

### T29 — Investigation team, with the debate round
- **Builds:** `team.py` with the six roles, `ask_specialists`, `submit_brief`, `submit_review`,
  `send_objection`, the debate round, and the `single` or `team` setting in `09_investigate`.
- **Covers:** FR-19, FR-20
- **Done when:** a test with the fake model shows the debate round happens at most once. A real
  team run on a planted scenario saves one run with steps from every agent it used, including
  at least one objection and its reply.

### T30 — The secret scenario and backtesting
- **Builds:** the `--with-hidden` option, the return-fraud scenario, the hidden answer key, its
  upload to `raw/_hidden/`, SC-1 and SC-2 checks that read it, and `backtest.py` with the two
  date windows and three scores.
- **Covers:** section 5.2, FR-21
- **You do:** regenerate the data with `--with-hidden`, upload it, and re-run the pipeline once.
- **Done when:** the existing SC-1 and SC-2 checks still pass, the four old scenarios are
  unchanged, and the hidden scenario's gaps appear in `findings` as `unexplained`. Tests show a
  hand-written perfect rule scores 100 percent precision on a small made-up example, and a rule
  that repeats an existing pattern scores high overlap.

### T31 — Discovery agent
- **Builds:** `discover.py` with its instructions and limits, `backtest_check`,
  `submit_findings`, and the candidate-rules table on the Agents tab.
- **Covers:** FR-21, FR-22
- **Done when:** a real run finishes inside its limits and saves at least one candidate rule,
  with scores for both windows, shown on the Agents tab.

### T32 — Marking every part
- **Builds:** `check_agents.py`, covering SC-7, SC-8, SC-10, SC-12, SC-13, SC-14 and SC-15.
- **Covers:** section 6
- **Done when:** the script prints PASS or FAIL for every check on real data, and the results
  are reported as they are.

### T33 — The agent's result on each row
- **Builds:** in the dashboard only, an agent line under each investigated row of the top risks
  and live alerts, and on each pattern card, read from the existing `GET /cases`; the expanded
  view with the evidence and steps; "Not investigated yet" on the rest. Removes the Cases tab,
  renames the Agents tab to "Agent activity", and rewrites each section's intro to say whether
  it shows past loss, live loss or a prediction.
- **Covers:** FR-23, FR-24, SC-16
- **Done when:** the dashboard builds, and in the browser every investigated row shows its cause
  and next action without a click, and a click shows its evidence and steps.

### T34 — The API starts an investigation
- **Builds:** `POST /investigations`, the background run, the reuse rules and the hourly cap;
  `investigate()` accepts a run that was created first, so the API can return its number at
  once.
- **Covers:** FR-25, NFR-15
- **Done when:** API tests with the fake model show a recent case and a running run are reused,
  a new run is started otherwise, and the sixth request in an hour is refused. One real request
  on the PC saves a finished case file.

### T35 — Investigate and Re-check buttons
- **Builds:** an "Investigate" button on every row without a result, including the product rows
  of "Where stock is lost"; a "Re-check" button in the expanded view; both open the expanded
  view straight away and show the steps as they arrive.
- **Covers:** FR-26, SC-17
- **Done when:** in the browser, clicking Investigate on an uninvestigated row shows the steps
  appear one by one, then the cause and next action on that row.

### T38 — The team behind every trigger
- **Builds:** `mode.py` with the `AGENT_MODE` setting (`team` by default, or `single`), used by
  the daily batch, the live watcher and the Investigate button; `investigate_team()` accepting
  a run created first; the stuck-run limit raised from 10 to 15 minutes, because a team run may
  take 10; `09_investigate`'s `mode` box defaulting to `team`. The single investigator stays as
  the fallback.
- **Covers:** FR-15, FR-16, FR-25, NFR-15
- **Done when:** tests with the fake model show each trigger runs the agent the setting picks,
  and the button's team run fills in the run it created. One real Investigate request on the PC
  saves a team case file, and its time and model calls are reported.

### T39 — Managers run the explorer
- **Builds:** `POST /discoveries`, which starts the explorer in the background and returns its
  run at once, with one run at a time and at most 2 a day; a "Look for new patterns" button on
  the Agent activity tab that opens the run and shows its steps live; rule cards with the theory
  in plain words, the held-out score as "right X times out of 10", and the SQL under "Details".
- **Covers:** FR-27, FR-28, NFR-16
- **Done when:** API tests with the fake model show a second request while a run is going gets
  that run, and a third start in a day is refused. In the browser, the button starts a real run
  whose steps appear one by one, then its rule cards.

### T40 — Adopt and retire a rule
- **Builds:** migration `0004`, adding `status` (`proposed`, `adopted` or `retired`) and
  `decided_at` to `candidate_checks`; `POST /checks/{id}/adopt` and `POST /checks/{id}/retire`;
  "Use this rule" and "Stop using" buttons on the rule cards.
- **Covers:** FR-29, NFR-17
- **You do:** apply migration `0004` to Supabase.
- **Done when:** API tests show a rule right fewer than 5 times out of 10 on the held-out period
  cannot be adopted, an adopted rule can be retired, and a rule that fails the SQL safety check
  is refused. In the browser, adopting and retiring a real rule changes its card.

### T41 — Adopted rules run in detection
- **Builds:** in `04_detection`, reading the adopted rules from Supabase, checking each one
  again with `check_sql`, running it on Silver over the whole history, and writing one rule-level
  finding per rule plus the `discovered` label on the product findings it explains; the S5
  check accepting `discovered` as well as `unexplained`; the dashboard showing these like any
  other pattern.
- **Covers:** FR-30, FR-31, SC-18, SC-19, SC-20
- **Done when:** tests on a small made-up example show an adopted rule produces its findings and
  a retired one stops producing them. A real `shrink-daily` run with one adopted rule ends green,
  and its findings appear on the dashboard.

---

## 8. Kept small on purpose

To keep this a PoC, the following were left out. Each one could be its own later step if it
turns out to be needed.

- **Live alert linking.** A repeat alert for the same place gets a new investigation, not a link
  to the last one. A cap of 5 an hour protects the budget instead.
- **Agents working at the same time.** Specialists run one after another.
- **More than one debate round.** One round is enough to make specialists defend their work.
- **Squeezing long conversations.** The explorer's 20-round limit keeps its conversation short
  enough that it never needs summarising.
- **A separate table of theories.** Each theory is stored with its candidate rule.
- **Accept and reject buttons.** Part F (T40) adds "Use this rule" and "Stop using" for the
  explorer's rules. They are a manager's decision, saved by the API; agents still never change
  the shrink data (NFR-7).
- **Separate screens for the team and discovery.** One Agents tab shows every kind of run. Part
  E renames it "Agent activity" and adds each run's result to the row it explains.
- **A weekly discovery Job.** Discovery is started by hand: from Part F (T39), by a manager's
  button on the dashboard, at most twice a day.
- **Any agent that acts in the world**, such as adjusting stock, closing findings or emailing
  someone.
- **Running Python code written by the model.** Model-written SQL is allowed only through
  `run_sql` and candidate rules, and only under NFR-13.
- **Pushing updates to the browser instantly** (Supabase Realtime). Polling every 2 seconds is
  enough here.

---

## 9. Part E — Agent results on every row (added after T32)

### 9.1 Why

A manager reads the dashboard by item: a top risk, a live alert, a pattern. Until now, the
agents' results lived on separate tabs (Cases, then Agents), with no link back to the item they
explain. So a manager could not tell which result belonged to which row.

Part E puts each result on the row it explains, and lets a manager ask for one where none
exists. The Cases tab (commit `894050d`) was a first try at this. T33 replaces it, but keeps its
`GET /cases` route as the data source.

### 9.2 What a manager sees

```
 W4 · P059   Risk 91%
   Agent: returns are logged for this product with no matching sale, mostly by EMP025.
   Next: review EMP025's returns at W4.                          high confidence   ▸ evidence
```

- An investigated row shows a second line with the likely cause and the next action, without a
  click. A click expands it to show the confidence reason, the evidence with its `[step n]`
  labels, and the agent's steps.
- A row with no result says "Not investigated yet", and from T35 offers an **Investigate**
  button.
- Each section says which question it answers: "Where stock was lost" (past), "Live alerts"
  (a loss that just happened), and "Top risks, next 30 days" (a prediction).

### 9.3 Requirements

- **FR-23 — Result on the row.** Each top risk, live alert and pattern card shows its newest
  case file's likely cause, next action and confidence, matched by subject (`risk_score` and
  `W3:P153`, `alert` and its id, `finding` and its id). The product rows of "Where stock is lost"
  have no result until T35, because no trigger investigates them.
- **FR-24 — One place for the log.** The Cases tab is removed. The Agents tab becomes "Agent
  activity", the full log of every run, for people who want to see how the agents work.
- **FR-25 — Start an investigation from the API.** `POST /investigations` takes a subject type
  and id. If that subject has a run that is `running`, or a `finished` case from the last 7 days,
  it returns that run. With `recheck: true` it skips the 7-day reuse, but never starts a second
  run while one is going. Otherwise it creates a run, starts the investigator in the background
  with `trigger="manual"`, and returns the new run id at once.
- **FR-26 — Buttons.** A row without a result gets an "Investigate" button, and the expanded
  view gets a "Re-check" button. Both call FR-25 and open the expanded view, which polls for
  steps as in section 1.3.
- **NFR-15 — Budget for clicks.** The API starts at most 5 investigations an hour, the same cap
  as the watcher (FR-16). A request over the cap gets a clear "try again later" answer, not an
  error page. Which agent runs follows the `AGENT_MODE` setting (T38): the team by default, or
  the single investigator. Neither gets `run_sql` (NFR-14).

### 9.4 Checks

- **SC-16 — Every result is on its row.** For every subject in `GET /cases` that is still shown
  on the dashboard, its row shows the same likely cause and next action.
- **SC-17 — A click gives one run.** Clicking Investigate twice, or from two browsers, on the
  same row starts exactly one run.

---

## 10. Part F — Discovery for managers (added after T38)

### 10.1 Why

The explorer (Part D) looks for kinds of loss the four rules do not know, and proposes new rules
with their scores. But today it only runs from the command line, and its rules are only shown,
never used. A manager can neither start it nor act on what it finds.

Part F gives the manager the whole loop, in three steps:

```
 T39  "Look for new patterns"   the explorer runs and proposes rules, shown in plain words
   │
   ▼
 T40  "Use this rule"            the manager adopts a good rule, or retires it later
   │
   ▼
 T41  daily detection            adopted rules run with the four built-in ones, and their
                                 findings appear on the dashboard and to the agents
```

### 10.2 Requirements

- **FR-27 — Start discovery from the API.** `POST /discoveries` starts the explorer in the
  background, with `trigger="manual"`, and returns its run id at once. If a discovery run is
  already going (started in the last 30 minutes), it returns that run instead.
- **FR-28 — Rules a manager can read.** Each proposed rule is shown as a card: its name, its
  theory in plain words, its held-out score as "right X times out of 10", and the share of
  lost money it explains. The SQL is shown only under "Details".
- **FR-29 — Adopt and retire.** A proposed rule can be adopted, and an adopted rule retired.
  Each decision is saved in `candidate_checks.status` with `decided_at`. Nothing is deleted, so
  the history of decisions stays.
- **FR-30 — Adopted rules run daily.** `04_detection` runs every adopted rule on Silver over the
  whole history, the same dates the four built-in checks cover. For each rule it writes one finding at level `rule` (places flagged, units and
  value lost, the rule's name and theory as evidence), and labels the product findings it
  explains as `discovered`, with the rule's name in `rules`. A retired rule produces nothing.
- **FR-31 — Seen everywhere.** These findings reach Supabase through `06_publish` like any
  other. The dashboard shows them as a pattern card and on the product rows, and the agents'
  `list_findings` returns them, so investigators can cite them.
- **NFR-16 — Budget for discovery.** At most one discovery run at a time, and at most 2 started
  from the dashboard per day. A request over the cap gets a clear "try again tomorrow" answer.
- **NFR-17 — Only safe, proven rules run.** A rule can be adopted only if it was right at least
  5 times out of 10 on the held-out period. `04_detection` checks every adopted rule's SQL again
  with `check_sql` (NFR-13) before running it, and skips, with a FAIL line, any rule that no
  longer passes. There are no logins in this PoC, so anyone who can open the dashboard can adopt
  a rule; that is acceptable for a demo, not for real use.

### 10.3 Checks

- **SC-18 — One discovery at a time.** Two clicks on "Look for new patterns" start one run.
- **SC-19 — Adopted means used.** After a rule is adopted, the next `shrink-daily` run writes its
  findings; after it is retired, the next run writes none.
- **SC-20 — Nothing breaks.** With an adopted rule, every existing check in `03_gold` and
  `04_detection` still passes. If the rule catches the hidden S5 scenario, S5's check counts
  `discovered` as found.
