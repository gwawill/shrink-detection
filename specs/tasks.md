# Tasks — Shrink Detection PoC

This is the build order. **Each task is one step and one commit.** We do them in order, and a task
starts only when you say go. Requirement IDs (`FR-…`, `NFR-…`, `SC-…`) point back to `spec.md`.

"Done when" is the check that must actually pass before the task is reported as finished.
"You do" lists anything only you can do, such as creating an account or pasting a key.

---

## Phase 1 — Local foundation

### T01 — Python project skeleton
- **Builds:** `pyproject.toml`, the `src/shrink/` package, `tests/`, `.env.example`, and the
  `.gitignore` entries for `data/`, `.env`, `secrets/` and the virtual environment. Sets up `uv`,
  pytest and ruff.
- **Covers:** NFR-5, NFR-6
- **You do:** install `uv` if it is not already installed.
- **Done when:** `uv run pytest` runs one placeholder test and passes, and `uv run ruff check`
  reports no problems.

### T02 — Fake world and stock events
- **Builds:** the generator for warehouses, products, employees, shifts and docks, and 180 days
  of honest stock events with small noise. Writes Parquet files into `data/`.
- **Covers:** FR-1, NFR-4
- **Done when:** two runs with the same seed give identical files, and a test proves expected
  stock equals counted stock (within the noise) when no shrink is planted (SC-1).

### T03 — Databricks Free Edition setup
- **Builds:** a click-by-click setup guide in `README.md`, the `databricks-sdk` Python library
  for reaching Databricks from the PC (token kept in the gitignored `.env`),
  and a Git folder linked to the GitHub repo. Confirms Free Edition's real limits.
- **Covers:** NFR-2, NFR-5
- **You do:** create the Free Edition account and a personal access token, fill in `.env`,
  then create the catalog, schema and Volume and the Git folder by hand in the UI.
- **Done when:** the README's connection check prints your email, and a check from the PC shows
  the Volume exists and is empty.

### T04 — Planted shrink and answer key
- **Builds:** the four planted scenarios from FR-2, mixed into the honest events, and
  `answer_key.json`.
- **Covers:** FR-2
- **Done when:** tests prove each scenario appears in the events exactly as the answer key
  describes it.

### T05 — Upload to Databricks
- **Builds:** a script that uploads the generated files into the Volume, skipping files that are
  already there.
- **Covers:** plan section 2, point 1
- **Done when:** the files are listed in the Volume, and running the script a second time uploads
  nothing new.

## Phase 2 — Pipeline on Databricks

### T06 — Bronze layer
- **Builds:** `databricks/01_bronze.py`, which loads raw files from the Volume into Bronze Delta
  tables, adding load time and source file name. Only new files are picked up.
- **Covers:** FR-4
- **Done when:** the row counts in Bronze match the uploaded files, and a second run adds zero
  rows.

### T07 — Silver layer
- **Builds:** `databricks/02_silver.py`, which handles duplicates, fixes types, joins in
  reference data, and sends broken rows to quarantine. Before this runs, the generator is
  extended to include a few deliberately broken rows.
- **Covers:** FR-5
- **Done when:** every deliberately broken row lands in `silver_quarantine` with a reason, and no
  duplicates remain in `silver_stock_events`.

### T08 — Gold layer
- **Builds:** the expected-stock logic in `src/shrink/shared/` (tested locally), and
  `databricks/03_gold.py`, which builds `gold_daily_position`.
- **Covers:** FR-6
- **Done when:** local tests of the expected-stock logic pass, and on Databricks the gaps appear
  only where the answer key says shrink was planted (plus noise).

## Phase 3 — Detection and prediction

### T09 — Where the loss happens
- **Builds:** gap rules (large gap, or repeating smaller gaps) in `databricks/04_detection.py`,
  writing to `gold_shrink_findings`.
- **Covers:** FR-7
- **Done when:** the findings are compared with the answer key and the score is reported (how
  many scenarios found, how many false alarms).

### T10 — How the loss happens
- **Builds:** the pattern rules and an Isolation Forest, added to the same detection notebook.
  Each finding gets a pattern label.
- **Covers:** FR-8
- **Done when:** all four planted scenarios are found with the right pattern label, and false
  alarms are under 10 percent (SC-2).

### T11 — Risk-score model with MLflow
- **Builds:** `databricks/05_risk_model.py` for features, a time-based train/test split,
  LightGBM, MLflow tracking, the `champion` alias, and `gold_risk_scores`.
- **Covers:** FR-9
- **Done when:** precision at top 20 is clearly above the random baseline (SC-3), and the run and
  the `champion` model are visible in MLflow.

## Phase 4 — Serving database

### T12 — Supabase tables and the publish step
- **Builds:** SQLAlchemy models in `src/shrink/db/`, Alembic migrations that create `findings`,
  `risk_scores`, `alerts` and `rag_chunks` (with pgvector switched on), and
  `databricks/06_publish.py`, which copies findings and risk scores into Supabase. First tests
  whether Databricks can reach Supabase at all; if not, builds the PC-side publish script from
  plan section 2 instead.
- **Covers:** FR-12 (data side), NFR-3, NFR-5
- **You do:** create the Supabase account and a free project, and put the database connection
  details in `.env` and in a Databricks secret scope.
- **Done when:** `alembic upgrade head` creates the tables, and after a publish run the row counts
  in Supabase match `gold_shrink_findings` and `gold_risk_scores` in Databricks.

## Phase 5 — Live stream

### T13 — Aiven Kafka, the producer, and the Databricks connection test
- **Builds:** a setup guide for the Aiven Kafka service and topic, connection settings in `.env`
  and `secrets/`, a producer that sends fake live events to the topic, and a small Databricks
  test that reads a few events from Aiven. Confirms the free plan's limits.
- **Covers:** FR-10, NFR-3, NFR-5
- **You do:** create the Aiven account and free Kafka service, download its connection files, and
  add the Kafka secrets to a Databricks secret scope.
- **Done when:** the producer sends events and a local test reader shows them arriving, and we
  know for sure whether Databricks can read the topic (this decides the direct path or the
  fallback).

### T14 — Live scoring consumer and streaming into Bronze
- **Builds:** a consumer that downloads the `champion` model once, scores each event, and writes
  alerts above a threshold into the Supabase `alerts` table. Extends Bronze to load live events,
  either straight from Aiven or through the file fallback, depending on the result of T13.
- **Covers:** FR-4, FR-10, plan section 2, points 2, 3 and 4
- **Done when:** an event gets a score in under five seconds (SC-4), high-risk events appear in
  `alerts`, and events sent by the producer show up in Bronze after the Bronze step runs.

## Phase 6 — Questions in plain English

### T15 — Incident notes and the search index
- **Builds:** the generator for fake incident notes and procedure documents (some about the
  planted scenarios, some noise), written once by Llama 3.3 on Databricks and saved, plus the
  index builder that turns notes and finding summaries
  into embeddings and stores them in `rag_chunks`.
- **Covers:** FR-3, FR-11 (finding part)
- **Done when:** a pgvector search for each planted scenario returns a related note among the top
  three results.

### T16 — Answers with Llama 3.3 on Databricks
- **Builds:** the answer step: find material, call Llama 3.3 on Databricks with the "answer only
  from sources" instruction, and return the answer with its sources.
- **Covers:** FR-11, NFR-3
- **Done when:** five test questions about the planted scenarios get the right cause with at
  least one real source each (SC-5).

## Phase 7 — API and dashboard

### T17 — FastAPI backend
- **Builds:** endpoints for findings, risk scores, alerts and questions, all reading from
  Supabase through SQLAlchemy.
- **Covers:** FR-12
- **Done when:** each endpoint returns correct data in tests, and the automatic docs page at
  `/docs` works.

### T18 — React dashboard
- **Builds:** pages for top risks, findings with the reason, live alerts, and a question box.
- **Covers:** FR-13
- **You do:** install Node.js if it is not already installed.
- **Done when:** the dashboard shows real data from the API, and a question asked in the box gets
  an answer.

### T19 — End-to-end demo
- **Builds:** a README walkthrough from a clean checkout to a working dashboard, including how to
  wake a paused Supabase project.
- **Covers:** SC-6
- **Done when:** following the README step by step, start to finish, works without extra fixes.

## Phase 8 — Running without a person (added after T19)

### T20 — Live events join the history in Silver
- **Builds:** Silver reads both Bronze tables, `bronze_stock_events` (history) and
  `bronze_live_events` (from Kafka), and merges them into one cleaned events table, with the
  same checks, quarantine and duplicate removal for both. Gold, detection and the risk model then
  include the live days without changes of their own.
- **Covers:** FR-10 (live events become part of the record), NFR-4
- **Why:** today nothing reads `bronze_live_events`, and Kafka deletes old messages, so live days
  would never count towards expected stock, findings or retraining.
- **Done when:** after sending live events and re-running 01 to 04, Silver's event count equals
  history plus live events (minus known bad rows), no live event appears twice, and the SC-2
  detection checks still pass.

### T21 — Schedule the pipeline as a Databricks Job
- **Builds:** a Databricks Job that runs `01_bronze` → `02_silver` → `03_gold` →
  `04_detection` → `06_publish` in order on a timer, each task starting only after the one
  before it succeeds, plus a second weekly Job for `05_risk_model`. The README explains how to
  set both up in the UI and how to get an email when a run fails.
- **Covers:** NFR-2, NFR-4
- **You do:** create the Jobs in the Databricks UI by following the README.
- **Done when:** one scheduled run finishes on its own with every task green, its Silver task
  counts the live events sent just before it, and Supabase's `published_at` shows that run's
  time, without any notebook being run by hand.

### T22 — Answers include the latest live alerts (dropped)
- **Status:** dropped. The question box keeps answering from findings, risk scores and notes
  only; live alerts stay on the dashboard's alerts tab.
- **Builds:** when a question names a warehouse or product, the answer step also reads that
  place's most recent rows from the Supabase `alerts` table and gives them to Llama as numbered
  sources, next to the findings, risk scores and notes. Alerts are read at question time, so
  they are current within seconds, while findings still refresh with the daily Job (T21).
- **Covers:** FR-10, FR-11
- **Why:** the live consumer writes alerts within about a second, but today's answers never look
  at them, so a question like "what is happening at W3 right now?" ignores the newest events.
- **Done when:** a test shows a question naming a place gets that place's newest alerts as
  sources (and none for other places), and a real question asked after sending live events
  cites at least one alert.

### T23 — Rebuild the search index in the daily Job
- **Builds:** a `databricks/08_build_index` notebook that runs as the last task of
  `shrink-daily`, after `06_publish`. It installs `fastembed`, reads the saved incident notes
  from the Volume and the just-published findings from Supabase, and replaces `rag_chunks`, the
  same way `uv run python -m shrink.rag.build_index` does on the PC. The upload script also
  sends `notes/notes.json` to the Volume, since today it lives only in the gitignored `data/`
  folder. README B6 adds the new task to the daily Job.
- **Covers:** FR-11, NFR-4
- **Why:** today the semantic search only sees new findings after someone runs `build_index`
  by hand, so answers can lag the daily Job by days.
- **You do:** add `08_build_index` as a task in `shrink-daily`, depending on `publish`.
- **Done when:** a scheduled run of `shrink-daily` ends with `08_build_index` green, it prints
  the stored chunk counts, and `rag_chunks` holds the same finding ids as Supabase's `findings`
  table, without running anything on the PC.

## Phase 9 — Agentic AI (added after T23)

These steps are specified in full in `specs/agent.md`, section 7, with their requirements
(FR-14 to FR-22, NFR-7 to NFR-14) and checks (SC-7 to SC-15). They are listed here so this file
still shows every step in order. "Agent" means a language model working in a loop with tools.

| Step | What it builds |
|---|---|
| T24 | the agent loop with tool calling, and a fake model for tests |
| T25 | the investigator, its tools, and its daily batch run (`09_investigate`) |
| T26 | the live trigger: a watcher that investigates each new alert |
| T27 | the Agents tab on the dashboard, and the `/runs` API |
| T28 | the SQL tool: agents write their own read-only SQL |
| T29 | the investigation team: coordinator, four specialists and a critic, with one debate round |
| T30 | the secret fifth scenario (return fraud; replaced by truck over-loading in T54) and backtesting |
| T31 | the discovery agent, which proposes and scores new rules |
| T32 | `check_agents`, which marks every agent against the answer keys |

**First marking (T32):** SC-7, SC-8, SC-12 and SC-13 pass. SC-10 fails (the investigator is
over-confident on quiet products near a known problem), and SC-14 and SC-15 fail (discovery did
not find the secret scenario). Any fixes for these would be new steps.

## Phase 10 — Agent results where managers look (added after T32)

Specified in `specs/agent.md`, section 9 (Part E), with FR-23 to FR-26, NFR-15, SC-16 and SC-17.
Today the agents' results sit on their own tab, with no link to the risk, alert or pattern they
explain. These steps put each result on its row, then let a manager ask for one.

| Step | What it builds |
|---|---|
| T33 | the cause and next action on each investigated row; the Cases tab removed; Agents tab renamed "Agent activity" |
| T34 | `POST /investigations`: start a run from the API, reuse recent ones, at most 5 an hour |
| T35 | "Investigate" and "Re-check" buttons, with the steps shown live on the row |

## Phase 11 — Is the prediction real? (added after T35)

The risk model (T11) was only ever compared with random guessing. Its inputs are mostly past
losses, so it may just be repeating "what lost stock last month will lose again".

| Step | What it builds |
|---|---|
| T36 | a simple rule (rank by units lost in the last 30 days) scored next to the model on the same test days, printed and logged to MLflow by `05_risk_model`, as information rather than a pass/fail check |
| T37 | every planted scenario keeps running until the last history day, so the risk model's test month still has loss to predict |

## Phase 12 — The team as the default (added after T37)

| Step | What it builds |
|---|---|
| T38 | one `AGENT_MODE` setting, `team` by default, so the daily batch, the live watcher and the Investigate button all use the six-agent team; the single investigator stays as the fallback |

## Phase 13 — Discovery for managers (added after T38)

Specified in `specs/agent.md`, section 10 (Part F), with FR-27 to FR-31, NFR-16, NFR-17 and SC-18
to SC-20. Today the explorer runs only from the command line, and its rules are never used.

| Step | What it builds |
|---|---|
| T39 | `POST /discoveries` and a "Look for new patterns" button, one run at a time and 2 a day; rule cards in plain words |
| T40 | migration `0004` and "Use this rule" / "Stop using", allowed only for rules right 5+ times out of 10 on held-out data |
| T41 | `04_detection` runs adopted rules daily, so their findings reach the dashboard and the agents |

## Phase 14 — A real brand (added after T41)

Specified in `spec.md`, section 7, with FR-32 to FR-34, NFR-18, SC-21 and SC-22. The PoC gets a
real brand's name, logo, colours and product lines from one gitignored file, with a neutral
brand as the fallback. Only labels change: the data, the scenarios and every score stay the same.

### T42 — Brand file and branded dashboard
- **Builds:** a small brand loader (`shrink.brand`) that reads `brand.local.json` from the
  project root, or the built-in neutral brand when that file is missing; a gitignored
  `brand.local.json` filled in for the real brand; `GET /brand` in the API; and a dashboard
  header with the logo, the brand name and the brand colours. The logo is a gitignored file in
  `dashboard/public/brand/`; without it the header shows the name only.
- **Covers:** FR-32, FR-33, NFR-18
- **You do:** put the logo image into `dashboard/public/brand/` yourself.
- **Done when:** tests show the loader returns the local brand when the file exists and the
  neutral brand when it does not; `git status` shows neither the brand file nor the logo; and
  the dashboard shows the logo, name and colours with the file, and the neutral brand without it.

### T43 — Branded products and warehouses
- **Builds:** the generator takes product-line names per category and warehouse names from the
  brand, and gives each product a style code. It makes exactly the same random choices as
  before (the same draws, in the same order), so only the names change.
- **Covers:** FR-34, SC-21
- **You do:** re-run the generator and the upload, then run `shrink-daily` and `shrink-weekly`.
- **Done when:** a test proves that, with the same seed, the events, quantities, prices and
  answer key are identical with and without the brand file, apart from names; and after the
  re-run, the SC-2 detection checks and the risk-model printout give the same numbers as before.

### T45 — Product and warehouse names on the dashboard (added after T43, built before T44)
- **Builds:** migration `0005` with two small Supabase tables, `products` and `warehouses`;
  `06_publish` copies them from the newest Bronze version; `GET /names` returns every name by
  id; and the dashboard shows names next to ids in the risk table, alerts, findings, pattern
  cards and headline cards.
- **Covers:** FR-35, SC-23
- **Why:** T43 put the brand's names into the data, but Gold, Supabase and the API carry only
  ids, so the names never reached the screen.
- **You do:** run `uv run alembic upgrade head`, then run `shrink-daily`.
- **Done when:** tests cover the publish and `GET /names`; after the Job, `06_publish` passes
  its check that every id in findings and risk scores has a name; and the dashboard shows names
  such as "Nike Pegasus 7 · P070".

### T46 — Names instead of ids everywhere on the dashboard (added after T45)
- **Builds:** the dashboard shows names only, with the id as a tooltip, and swaps every whole
  warehouse or product id for its name inside texts too: pattern evidence, case files, run
  titles, the step timeline, and question-box answers and sources. Products that share a name
  also show their style code. The question box turns names back into ids before asking, because
  the answer step finds places by id. Agents, rules and data keep using ids.
- **Covers:** FR-35
- **Why:** after T45, ids still showed under each name and inside every sentence written by
  detection, the agents and the question box; and 61 of the 200 products share a name.
- **Done when:** the dashboard build passes, a check of the swap shows whole ids become names
  while dock, finding and employee ids stay as they are, and on the dashboard no warehouse or
  product id appears outside tooltips.

### T47 — A brand-website layout for the athletic style (added after T46)
- **Builds:** the dashboard becomes a page of full-width parts: a header with the logo and a
  menu that jumps to each section, a black "hero" banner with a huge uppercase headline and the
  headline numbers, full-width sections in white and light grey (question box, loss patterns,
  the tabbed tables) with big uppercase headings, and a dark footer. Modelled on the layout of
  big sportswear career sites, with our own words and no photos. The default style keeps its
  original look on the same layout.
- **Covers:** FR-33
- **Done when:** the dashboard build passes, and with the athletic brand the page shows the
  menu, the hero, the alternating sections and the footer, with every table, button and agent
  feature still working; with the neutral brand it looks as before.

### T48 — Cards and lists in the athletic style (added after T47)
- **Builds:** pattern cards become flat white tiles with the loss as a big headline number, the
  place in bold, the pattern as small uppercase text with a dot, and units and dates on one
  grey line; the agent's result loses its tinted box. Tables read like a results list: thin
  lines, plain bold ranks, a thin black risk line, no coloured badges. "See evidence",
  "Investigate" and "Re-check" become text links; "Show all", "Look for new patterns" and "Use
  this rule" become solid black buttons. Athletic style only.
- **Covers:** FR-33
- **Done when:** the dashboard build passes, and with the athletic brand the cards, tabs,
  tables and buttons show the new look while every button still works; the default style is
  unchanged.

### T49 — A compact results list for the tables (added after T48)
- **Builds:** in the athletic style, the risk column gets a fixed width instead of half the
  page, ranks are smaller, and the agent's note under each row is indented under the names,
  kept to a readable width, and cut to two lines of cause and one of next step. The other tabs
  follow: agent notes start under the first column, pattern names are small uppercase text,
  run status is a plain outlined tag, and "Look for new kinds of loss" is a flat grey panel.
- **Covers:** FR-33
- **Done when:** the dashboard build passes and all four tabs read as compact lists in the same
  style, with every link and button still working.

### T50 — Fewer, clearer columns for alerts and losses (added after T49)
- **Builds:** "Live alerts" goes from six columns to three: where, what happened (with when
  underneath), and the risk; the event id column goes. "Where stock is lost" goes from six to
  two: where (with the pattern, short counts, units and dates on a grey line underneath) and the
  money lost, shown as a big number in the athletic style. Both styles get the new columns.
- **Covers:** FR-33
- **Done when:** the dashboard build passes, both tabs show the new columns with names that wrap
  instead of squeezing, and the agent notes and buttons under each row still work.

### T44 — Branded agents, notes and answers
- **Builds:** the agents' instructions, the incident-note and procedure prompts, and the
  question-box prompt use the brand's name and description. The upload sends the brand file to
  the Volume, so `09_investigate` on Databricks uses it too. The incident notes are rewritten
  once with the brand (a few dozen model calls).
- **Covers:** FR-34, NFR-18, SC-22
- **You do:** re-run the note writer and the upload, then run `shrink-daily`.
- **Done when:** tests show every prompt names the brand from the loader; a real team
  investigation and a real question-box answer name the brand; and a search of the tracked files
  finds none of the brand file's product-line names.

## Phase 15 — A map of where stock is lost (added after T50)

Specified in `spec.md`, section 8, with FR-36 to FR-38, NFR-19, SC-24 and SC-25. The idea comes
from location-data products: sites as dots on a map, sized and coloured by what happens there,
with a click for the details. The earlier idea of employee names and dock labels is not dropped;
it will get its own number when we come back to it.

### T51 — Warehouse locations
- **Builds:** a latitude and longitude for each warehouse: the generator knows its cities'
  coordinates, and the brand file can give its own warehouses' coordinates. Both go into the
  warehouses file, then into Bronze, and `06_publish` copies them to Supabase (migration `0006`
  adds two columns to `warehouses`).
- **Covers:** FR-36
- **You do:** run `uv run alembic upgrade head`; regenerate and upload the data; run
  `shrink-daily` (`01_bronze` may stop once on the new columns; use "Repair run").
- **Done when:** a test proves the events and answer keys stay identical (SC-21) and every
  warehouse has coordinates; after the Job, `06_publish` passes a check that every warehouse in
  Supabase has a location.

### T52 — Map data from the API
- **Builds:** `GET /map`, returning each warehouse's location, money lost, number of findings
  and live alerts, and highest risk score, and each transfer route with its short transfers and
  units lost, read from the findings Supabase already has.
- **Covers:** FR-37
- **Done when:** tests with a small database prove the totals per warehouse and the routes are
  right, and a warehouse with nothing to report still appears with zeros.

### T53 — The map on the dashboard
- **Builds:** a "Map" section under the hero, with its own menu link: a map (Leaflet, a small
  free map library, with free map tiles) showing each warehouse as a dot sized by money lost
  and coloured by risk, transfer routes as lines with short-arriving ones in a warning colour,
  and a summary panel when a warehouse is clicked. In the athletic style the map and panel are
  black and white with the warning colour as the only colour.
- **Covers:** FR-38, NFR-19, SC-24, SC-25
- **Done when:** the dashboard build passes; on the real data every warehouse sits at its city,
  the planted transfer route is the one drawn in the warning colour, and clicking a warehouse
  shows its summary with names, not ids.

## Phase 16 — A realistic secret scenario (added after T53)

Specified in `specs/agent.md`, section 5.2. The secret fifth scenario, S5, tests whether the
explorer agent can find a kind of loss no rule knows. Until now it was return fraud, which had
no motive in a warehouse. It becomes truck over-loading: one loader at W4 puts extra units on
outgoing trucks for an outside driver and records only the ordered quantity. The four main
scenarios, and so every existing detection number, stay the same.

### T54 — Truck over-loading as the secret scenario
- **Builds:** `hidden.py` plants truck over-loading instead of return fraud: at W4, on some of
  one evening-shift loader's shipments, a few extra units leave unrecorded, so the next counts of
  those products come up short. It keeps its own random numbers and runs only to the last
  history day (live days stay clean), and the hidden answer key names the loader, the products
  and the units lost.
- **Covers:** FR-27 (the explorer's test), NFR-4
- **Done when:** tests prove the four main scenarios and their answer key are identical with and
  without the hidden scenario; that the extra units only follow the loader's shipments at W4;
  that counts after them come up short by exactly the stolen units; and that the four detection
  patterns do not explain these losses, so they show as `unexplained`.

### T55 — Checks, notes and README for the new scenario
- **Builds:** the README describes the new scenario, its size, and the one-time live restart
  when switching from the old return-fraud data. `check_agents` needs no change: it marks the
  explorer only from the hidden key's warehouse, products and incidents, which the new key still
  has (a rule passes if it flags the over-loaded products and holds up on held-out data).
- **Covers:** SC-14, SC-15
- **You do:** regenerate with `--with-hidden`, upload, run `shrink-daily`, then run the
  explorer ("Look for new patterns") and `check_agents`.
- **Done when:** `04_detection` still passes with the S5 gaps labelled `unexplained`, and
  `check_agents` reports whether the explorer found the loader.

## Phase 17 — Foot traffic around each warehouse (added after T55)

Specified in `spec.md`, section 9, with FR-39 to FR-41, NFR-20, SC-26 and SC-27. Fake weekly
site activity in the privacy-safe style of location-data companies. **Revised after T57:** the
night-theft use (day/evening/night shares and the S1 trace) is dropped, because real data hides
places with fewer than 50 phones, so a few night thieves could never show. T58 to T60 replace
it with two uses that fit how such data works: activity against recorded work, and ranking
sites.

### T56 — Weekly foot-traffic data
- **Builds:** the generator writes `foot_traffic.parquet` (per warehouse and week: visits and
  day/evening/night shares, with the weak S1 trace); the upload sends it and Bronze loads it.
- **Covers:** FR-39, FR-40, NFR-20, SC-26, SC-27
- **Done when:** tests prove events and answer keys are unchanged, every row is one
  warehouse-week, and the S1 trace exists but stays weak.

### T57 — Foot traffic in Silver, Gold and detection
- **Builds:** a cleaned `silver_foot_traffic`; Gold lines each warehouse-week's foot traffic up
  with its losses; the night-theft finding cites the night-share trend when it supports it.
- **Covers:** FR-41
- **Done when:** the pipeline checks pass, and S1's finding mentions the night-share rise.

### T58 — Realistic site activity (replaces the night-theft version)
- **Builds:** the generator's foot traffic becomes weekly visits to the whole site only: driven
  by the people on shift and the stock that really moved, at the scale of a large distribution
  centre, with estimation noise. The day/evening/night shares, the S1 trace and the night-theft
  evidence sentence are removed from the generator, Silver, Gold and detection.
- **Covers:** FR-39, NFR-20, SC-26
- **Done when:** tests prove events and answer keys are unchanged, every row is one
  warehouse-week with at least 50 visits, and nothing about night shares remains.

### T59 — Activity against recorded work (dropped)
- **Status:** dropped after measuring it. A warehouse records about 9,900 units a week, the
  planted stories move only 8 to 25 units a week differently from the books (0.1% to 0.25%),
  and the normal week-to-week swing in units per visit is about 13%: the signal is 50 to 100
  times smaller than the noise. Comparing site activity with recorded work can only catch
  large-scale record faking, which no planted story does, and planting one just to fit the
  method would be dishonest. FR-40 is not built.

### T59 (original plan, kept for the record)
- **Builds:** Gold's weekly table adds the units the books say were handled and the units per
  visit; detection adds one sentence to a finding when its warehouse's units per visit drift
  well away from its own normal during the loss period.
- **Covers:** FR-40, SC-27
- **Done when:** tests show the comparison only speaks when the drift beats that warehouse's
  normal noise, and the pipeline checks pass.

### T60 — Ranking sites on the map
- **Builds:** `GET /map` adds each warehouse's weekly visits, its activity rank, and its money
  lost per 1,000 visits; the map panel shows them.
- **Covers:** FR-41, SC-27
- **Done when:** tests check the ranks and that loss per 1,000 visits equals money lost divided
  by visits, and the map panel shows them.

### T61 — Transfer routes along real roads (added after T60)
- **Builds:** `python -m shrink.shared.road_routes` fetches, once, the road route between every
  pair of the generator's cities from OSRM (a free open-source route planner on OpenStreetMap
  data) and saves them in `src/shrink/shared/road_routes.json`; `/map` gives each route its road
  path and length; the map draws one line per pair of warehouses along the road, faint by
  default, dark for the selected warehouse's routes, and orange for routes arriving short.
- **Covers:** FR-38
- **Done when:** tests check every city pair has a saved road and that a road is turned around
  for the other direction; the dashboard build passes and the map shows roads, not straight
  lines.

## Phase 19 — Premium redesign "Graphite & Signal" (added after T61)

The dashboard grew three designs stacked on top of each other (the original soft look, a
sportswear "athletic" layer with 169 override rules, then fixes on fixes), so spacing, radius,
type and states drifted between sections. This phase rebuilds the look as one design system:
a calm monochrome interface (near-black ink, layered greys, hairline borders), Geist and Geist
Mono type with tabular numbers, one signature colour (signal orange) kept for risk, and a
distinct visual language for agent output. No business logic, API or feature changes.

| Step | What it builds |
|---|---|
| D1 | the design system (colour, type, space, radius, shadow and motion tokens, light and dark), a stylesheet rewritten from scratch over every existing component, and a refined header, navigation, hero and footer |
| D2 | the overview: metric cards with real breakdowns and small charts from existing data |
| D3 | tables: search, sortable columns and filter chips, in the browser on the loaded data |
| D4 | the AI interface: answers, case files, agent notes, the run timeline and rule cards |
| D5 | the map and its analytics panel |
| D6 | motion, responsiveness and a final quality pass |

## Phase 20 — Area crime: context, and a model experiment (added after D6)

Specified in `spec.md`, section 10, with FR-42 to FR-47, NFR-21 and SC-28 to SC-30. Real FBI
property-crime rates per city, shown on the map as context, and used in a clearly labelled
simulated-assumption experiment: higher area crime means more break-ins.

Order: T62, T63, T64 (built, then replaced), T66, then T65. A realism review after T64 found
that small nightly thefts by outsiders are not how distribution centres lose stock; T66
replaces them with rare break-ins, and T65 becomes a site-level check. The review also found
S1 and S2 far too loud; they are rebuilt in Phase 21. S3 and S4 stay as they are by decision.

### T62 — Area crime rates from the FBI API
- **Builds:** a script that finds each generator city's police department through the FBI Crime
  Data Explorer API, fetches its property-crime rate per 100,000 people for the latest full
  year and the US rate, and saves them with source, year and population coverage in
  `src/shrink/shared/area_crime.json`.
- **Covers:** FR-42, NFR-21
- **You do:** get a free key at api.data.gov and put it in `.env` as `FBI_API_KEY`.
- **Done when:** the file holds a rate, US rate, year and coverage for every city that reports
  one, and tests check its shape.

### T63 — Area crime on the map
- **Builds:** `/map` adds each warehouse's area crime rate and ratio to the US rate; the panel
  shows an "Area context" block (source and year) and the "outside or inside?" reading.
- **Covers:** FR-43, SC-28
- **Done when:** tests check the rate and ratio per warehouse and that a city without one shows
  nothing; the panel shows the block with its label.

### T64 — Background outside theft (simulated assumption) — built, then replaced by T66
- **Builds:** the generator plants a small, steady unrecorded outside theft at every warehouse,
  scaled by its area crime ratio, with its own random numbers; the answer key gains S6
  "background theft"; the gap checks count it as planted.
- **Covers:** FR-44, NFR-21, SC-29
- **You do:** regenerate, upload, and run `shrink-daily`.
- **Done when:** tests prove S1 to S5 are unchanged, the losses scale with the crime ratio, the
  gap checks pass, and detection's false alarms stay under 10%.

### T66 — Break-ins replace background theft
- **Purpose:** give area crime a realistic job: rare, large break-ins, more often in
  higher-crime cities.
- **Builds:** S6 becomes break-ins: on rare nights outsiders take several cartons (about 20 to
  60 units) of one to three popular ordinary products; the nightly chance is a base chance
  times the area crime ratio (about one break-in in 180 days at the US rate); later counts are
  lowered; a security note is written for each break-in; the answer key's S6 entry describes
  the break-ins and states the assumption. The small nightly thefts from T64 are removed.
- **Input:** the finished events, the warehouses' cities, `area_crime.json`.
- **Output:** lowered counts, the S6 answer key, the security notes; the gap and false-alarm
  checks count the break-ins as planted.
- **Covers:** FR-46, NFR-21, SC-29, SC-30
- **You do:** regenerate, upload, and run `shrink-daily`.
- **Done when:** tests prove S1 to S5 are unchanged, the gaps add up exactly, each break-in
  shows as one large gap with a note for the same night, higher-crime cities get more
  break-ins, none fall in the live days, and detection's false alarms stay under 10%.

### T65 — The site-level check (runs after T66)
- **Purpose:** see whether the area crime figure helps forecast where break-ins happen.
- **Builds:** a check that fits two forecasts of break-ins per warehouse on the earlier part of
  the history (every site the same; scaled by area crime) and compares them with the break-ins
  in the last part; it prints and logs both errors, the number of break-ins, the assumption,
  and a plain warning that five sites make the result weak.
- **Input:** the break-ins as the counts and security notes show them, and `area_crime.json`.
- **Output:** the comparison in the printout and in MLflow.
- **Covers:** FR-47, NFR-21
- **You do:** run `shrink-weekly`.
- **Done when:** tests check both forecasts on hand-made break-ins, and the printout shows both
  errors and states the assumption.

## Phase 21 — Realistic insider scenarios (added after T65)

Specified in `spec.md`, section 11, with FR-48 to FR-51, NFR-22, SC-31 and SC-32. S1 and S2 keep
their story but become quiet enough to be believable: a small, steady loss hidden among normal
noise. Only existing data is used. S3, S4 and S5 stay as they are; S6 is Phase 20's break-ins.
This phase runs after T66 and T65.

### T67 — Quiet insider theft (S1)
- **Purpose:** make S1 the size and shape of real insider theft, and still catch it.
- **Builds:** the generator's S1 becomes one night-shift employee at W3 taking one or two units
  on about one in three nights, leaning towards small, easy-to-sell products and growing slowly,
  about 60 to 120 units in all; the answer key names the employee. Detection replaces
  `expensive_products` with a pattern for a warehouse with far more small, repeated,
  unexplained gaps than its peers, with the product mix as evidence.
- **Input:** the world, the existing shifts and employees.
- **Output:** new S1 events and answer key; the new pattern's findings.
- **Covers:** FR-48, FR-50, NFR-22
- **Done when:** tests prove the S1 size and lean, that S2 to S6 are unchanged, that the gaps
  add up exactly, that the new pattern flags W3 on the full dataset, that S5 stays
  `unexplained`, and that false alarms stay under 10%.

### T70 — A sturdier one-dock check (added during T67)
- **Purpose:** stop `one_dock` flagging a dock with no planted problem. In small worlds it did so
  on about a third of seeds (found when T67 reshuffled the data and a false W4 dock "explained"
  S5's losses).
- **Builds:** `one_dock` also needs at least 8 short counts after the dock's deliveries, and a
  short-count rate at least 3.5 times that after the warehouse's other docks' deliveries, not
  only after "no delivery". Busy products get more deliveries and lose more stock whatever dock
  they use, which is what fooled the old comparison.
- **Covers:** FR-8, SC-2
- **Done when:** hand-made tests show each new condition stops a false dock; small worlds that
  used to flag a false dock flag only W5-D2; on the full dataset S4 is still found and false
  alarms stay under 10%.

### T71 — A risk model for quiet scenarios (added during T68)
- **Purpose:** keep the risk model clearly better than random now that S1 and S2 are quiet. With
  them, the old model ranked busy products that had never lost anything, passed the weekly
  "3 times random" check only narrowly, and lost to the simple rule.
- **Builds:** a calmer LightGBM model (100 trees of 7 leaves, at least 50 rows a leaf, no extra
  weight on the rare "yes" rows); a monotone constraint so more recent shortfall can only raise
  the risk; `unit_price` stays in the rows but is no longer a feature. The goal is unchanged:
  3 or more units short in the next 30 days. The model tests use the full dataset, because a
  small world's test month has too few shortfalls to judge a top 20.
- **Covers:** FR-9, SC-3
- **You do:** run `shrink-weekly`.
- **Done when:** on the full dataset the top 20 is at least 3 times random on several seeds,
  and a test shows more shortfall never lowers a score.

### T72 — Label large S1 gaps at the flagged warehouse (added during T68)
- **Purpose:** an S1 product that loses 5 or more units between two counts is real insider
  theft, but `many_small_losses` only adds up gaps under 5 units, so it stays "unexplained"
  and counts as a false alarm.
- **Builds:** two limits for a "small" gap. Judging whether a warehouse is flagged still counts
  gaps of up to 4 units (noise-sized), so S5's bigger gaps cannot tip W4 over; labelling at a
  flagged warehouse counts gaps of up to 5 (less than a carton of 6, which break-ins take).
- **Covers:** FR-50, SC-31
- **Done when:** a hand-made test labels such a product `many_small_losses` while a break-in
  sized gap stays "unexplained"; false alarms on the full dataset do not rise.

### T68 — Quiet fake write-offs (S2)
- **Purpose:** make S2 hide among honest damage write-offs, as real write-off fraud does.
- **Builds:** S2's fake write-offs fall to about two to three times colleagues' median, only on
  some of the employee's shifts, leaning towards small, easy-to-sell products.
  `employee_writeoffs` is retuned to still flag that level, and its evidence compares product
  mix with colleagues'.
- **Input:** the world, the existing employees and their write-offs.
- **Output:** new S2 events and answer key; retuned write-off findings.
- **Covers:** FR-49, FR-51, NFR-22
- **Done when:** tests prove the S2 rate against colleagues, that the right employee is flagged
  on the full dataset, that no honest employee is, and that false alarms stay under 10%.

### T69 — Agents, notes, dashboard and the total
- **Purpose:** make every place that talks about S1 and S2 tell the new story.
- **Builds:** the agents, `check_agents`, the API and the dashboard use the new S1 pattern name
  and wording; the incident notes and README describe the quieter scenarios; the generator
  prints the total planted loss as a share of value shipped out.
- **Covers:** SC-31, SC-32
- **You do:** regenerate with `--with-hidden`, upload, run `shrink-daily`, rewrite the notes
  (`write_notes --force`) and upload again, then run `check_agents`.
- **Done when:** `04_detection` and `check_agents` pass on the new data, and the printed total
  is roughly 0.1 to 0.5%.

### T73 — Investigators judge the product, not the warehouse (added during T69)
- **Purpose:** stop the investigator and the team blaming a clean product on a known problem
  elsewhere in its warehouse. In T69's `check_agents` run, all three quiet products were at W2,
  where the S2 fraudster works. Their own data showed nothing missing, yet both agents named
  `employee_writeoffs` with medium or high confidence, citing the W2 notes and finding (SC-10
  0 of 3, SC-12 failed).
- **Builds:** one shared rule in the investigator's and the team's instructions. A finding or
  note about a warehouse, employee, dock or route explains this product only if the product's
  own data shows it: that employee wrote it off, its counts came up short, its deliveries came
  through that dock, or its transfers arrived short. Notes and findings about other products do
  not count. If the product's own data shows none of that, the answer is `unknown` with
  confidence `low`. The critic objects to a "fits" that rests only on warehouse-wide evidence.
- **Widened during T73:** the first version made the team answer "unknown" on S1, S2 and S4
  too. Quiet S2 wrote off its busiest product only twice in five months, so the last 30 days
  (all `stock_gaps` and `event_breakdown` show) held nothing. The rule now tells agents that
  have `run_sql` to check the product's whole history in `silver_stock_events` before deciding,
  with an example query that passes the SQL safety check. On the current data that history
  shows EMP010's write-offs on the S2 product and none on the three quiet products.
- **Widened again during T73:** the model did not follow the written rule reliably. Each prompt
  fix moved the mistake somewhere else. `list_findings` with a product id also hides
  employee-level findings, so the prompts now say to look those up by warehouse. The lasting fix
  is a code check (`check_product_link` in `tools.py`). For a product, `submit_case` with a
  pattern other than `unknown`, and a specialist's "fits" brief, must cite a step that read
  that product's own data and shows the link. For `employee_writeoffs` it must show a flagged
  employee. For `one_dock` it must show a flagged dock. For `many_small_losses` it must show
  missing stock, the product's own finding, or a query. For `transfer_mismatch` it must show
  transfers or a query. Notes searches never count. A refusal goes back to the agent as an
  error, so it can look again or answer `unknown`.
- **Tuned after the first `check_agents` with the check (SC-7 fell to 1 of 4):** a refusal now
  names the steps that could count. An empty 30-day result for a product points to the older
  history in `run_sql`. `list_findings` for a warehouse and product also lists that
  warehouse's employee, dock and route findings, but only the product's own rows count for the
  check, from any list. The critic no longer second-guesses product data the check accepted.
- **Covers:** SC-10, SC-12
- **You do:** run `uv run python -m shrink.agent.discover`, then `check_agents`.
- **Done when:** tests show the rule is in every agent's instructions; `check_agents` passes
  SC-10 and SC-7 still passes.

### T74 — The team keeps a link the product check accepted (added after T73)
- **Purpose:** after T73 the team was right on 4 of 7 subjects and the single investigator on
  6 (SC-12 failed). In both misses a specialist found the real link and its "fits" brief passed
  the product check. Then the critic objected for reasons the T73 rule rejects: on S2 (run 155)
  that two write-offs are "not unusually high", and on S1 (run 153) that nothing went missing
  in the last 30 days. The specialist's reply gave the link up and the coordinator answered
  `unknown`.
- **Builds:** the critic must not object to a checked "fits" because the product's own link is
  small or older than 30 days. When an objection goes back to a specialist whose brief said
  "fits", the reply task says the brief passed the product check, which steps showed the link,
  and that those steps can be cited again. The specialist keeps "fits" unless it finds evidence
  that the link is wrong, not just that it is small or old.
- **Widened during T74:** the prompts fixed S2 but not S1 (run 166). The critic objected that
  P164 had "no gaps in stock", and the reply said "does_not_fit" while citing P164's own short
  count. So the rule is now in code: a reply to an objection against a "fits" that passed the
  product check must keep "fits". It may lower its confidence. If the reply does not finish,
  the earlier "fits" stays at confidence `low`. Quiet products are not affected, because the
  check refuses their "fits" in the first place.
- **Covers:** SC-12
- **You do:** run `check_agents`.
- **Done when:** tests show the new critic rule and the reply text; `check_agents` passes SC-12,
  and SC-7 and SC-10 still pass.

### T75 — Agents do not give up a link the product's data shows (added after T74)
- **Purpose:** T74's `check_agents` run passed SC-12 but SC-7 fell to 2 of 4. In both misses
  an agent dropped a link that the product's own data showed. The single investigator on S4
  (run 179) cited only the dock finding and notes, was refused, and answered `unknown`,
  although its step 3 showed P031's deliveries through the flagged dock W5-D2. On S2 (run 176)
  the team's write-offs specialist kept its checked "fits", but the coordinator answered
  `unknown` anyway.
- **Builds:** when the product check refuses, it names the steps that clearly show the link in
  the product's own data, so the agent can cite them. A query counts when it is cited, but it
  is never named, because the check cannot read what its numbers mean and naming it could
  push a quiet product towards a wrong answer. The coordinator's `submit_case` must name a
  pattern whose checked "fits" still stands. It may use confidence `low`. With no checked
  "fits", `unknown` stays allowed. A test for this found that the check accepted any
  `stock_gaps` step as transfer evidence, because its totals always name the transfer columns.
  Transfer evidence is now the product's own `transfer_mismatch` finding, transfer events from
  `event_breakdown`, or a cited query.
- **Covers:** SC-7, SC-12
- **You do:** run `check_agents`.
- **Done when:** tests show the named steps and the coordinator rule; `check_agents` passes
  SC-7, SC-10 and SC-12.

## Phase 22 — A manager's dashboard (added after T75)

The dashboard still reads like a brand's website: a large banner with a headline, full-width
sections down one long scroll, and a footer. Managers use it as a working tool, so this phase
turns it into an application: navigation in a sidebar, one page per area, and the important
numbers and lists on one screen. The stylesheet had grown to 33 layers of fixes over earlier
designs, so it is rebuilt from scratch. No business logic, API or feature changes.

| Step | What it builds |
|---|---|
| E1 | the app shell: a left sidebar, a slim top bar, one page per area (switched by the address's `#...`), no banner or footer, and a stylesheet rebuilt from scratch on new tokens |
| E2 | the overview grid: KPI tiles with trends, a loss chart, the live alerts feed, top risks and the latest agent cases |
| E3 | the data pages: full-height tables with sticky headers, and a side panel with each row's detail |
| E4 | the map and Ask pages, a light/dark switch, small screens, and a final polish pass |

### E1 — The app shell
- **Purpose:** make the dashboard look and behave like an application rather than a website.
- **Builds:** a fixed left sidebar with the pages (Overview, Map, Risks, Alerts, Losses,
  Agents, Ask) and the brand; a slim top bar with the page title and the live indicator; each
  page shows only its own components. The hero banner and the footer go. `styles.css` is
  rewritten from scratch: tokens for colour, type, space and radius in light and dark, and
  styles for every class the components use, with no override layers.
- **You do:** `npm run dev` in `dashboard`, then open every page in the sidebar, in light and
  dark mode.
- **Done when:** `npm run build` succeeds; every page shows its components with no unstyled
  parts; the browser's back button moves between pages.

### E2 — The overview grid
- **Purpose:** let a manager see on one screen how much is lost, where, and what to look at
  first, with a link from each panel to its full page.
- **Builds:** four headline tiles (stock lost, highest risk now, live alerts, agent cases); a
  "Loss by warehouse" chart, one bar per warehouse split by pattern, with a hover tooltip, a
  legend and a table view; the newest live alerts; the top risks with what the agent found;
  and the latest agent cases. The pattern cards move to their own "Patterns" page. The
  pattern colours keep one fixed order everywhere, and the dark-mode ones were re-stepped to
  pass the palette validator. Trend lines are left out: the API has no daily series, and E2
  does not change the API.
- **You do:** `npm run dev` in `dashboard`, open the overview, hover the chart's bars, switch
  it to Table, and follow each "View all" link.
- **Done when:** `npm run build` succeeds; every overview panel shows data in light and dark
  mode.

### E3 — The data pages
- **Purpose:** make the Risks, Live alerts, Losses and Agent activity pages quick to scan. Each
  row had the agent's text in a second row underneath, so lists were long and hard to compare.
- **Builds:** one line per row, with an "Agent" column showing the pattern the agent named (or
  "Not investigated"). Clicking a row, or Enter on it, opens a side panel with the row's
  details, what detection saw, and the agent's result, where "Investigate with AI" and the
  evidence now live; an agent run opens its case file and timeline there. Escape or × closes
  it. Each table page fills the screen and only the table scrolls, so its header row stays in
  view. On screens 1600 px and wider the page makes room for the panel. "Show all" goes,
  because the table scrolls: the alerts page now loads 50 alerts and the losses page 100
  products.
- **You do:** `npm run dev` in `dashboard`, open each data page, click rows, scroll a long
  table, and close the panel with Escape.
- **Done when:** `npm run build` succeeds; each data page opens the right row's panel in light
  and dark mode.

### E4 — Map, Ask, light/dark and phones
- **Purpose:** finish the dashboard. The map and Ask pages still looked like website sections,
  the theme only followed the computer's setting, and phones had to scroll tables sideways.
- **Builds:** a switch in the top bar for System, Light or Dark, remembered in the browser and
  applied before the page draws, so it never flashes the wrong colours. The map fills the
  screen below the top bar, with one short line on how to use it, and its warehouse panel
  scrolls beside it. Ask is one centred column, like a search page, with example questions as
  cards until the first answer. On phones, tables keep only their main columns (the rest is in
  the side panel), long names wrap, and the Live label shrinks to its dot. The map panel's
  numbers use the same font as the tables.
- **You do:** `npm run dev` in `dashboard`, try each theme button and reload, open the map and
  Ask pages, and narrow the window to phone size.
- **Done when:** `npm run build` succeeds; the theme choice survives a reload; no page scrolls
  sideways at 390 px wide.

## Phase 23 — An advanced dashboard: trends first (added after E4)

Phase 22 made the dashboard an application, but its numbers have no history: a card says
"$59,807 lost" with nothing to compare it to. 2026's leading dashboards (Stripe, Vercel, Linear,
Cube, Plausible) put change over time first: KPI tiles with a sparkline and a change against the
last period, a time-series chart with a range picker, a quiet dark-first style with one accent,
dense pages with little explanatory text, and AI insights that show their reasoning. Supabase
only holds 30 days of daily gaps, which are too spiky to draw (most days have no count), so the
first step publishes the weekly history Gold already computes.

| Step | What it builds |
|---|---|
| F1 | weekly loss history: Gold's weekly loss per warehouse copied to Supabase, and `GET /trend` to read it |
| F2 | the overview around trends: sparklines and "vs previous 4 weeks" on each card, and a loss-over-time chart with a range picker |
| F3 | a quieter, denser style: dark-first polish, less explanatory text on every page, faster first paint |
| F4 | an insights strip: what changed recently and why, with the numbers behind each sentence |

### F1 — Weekly loss history
- **Purpose:** give the dashboard real history to draw trends from. Gold's weekly site table
  (`gold_foot_traffic`, T57) already has each warehouse-week's units and money lost, but only
  its visits were copied to Supabase.
- **Builds:** migration 0008 adds `loss_units` and `loss_value` to `site_activity`; the publish
  step copies them; `GET /trend` returns each week's total loss and each warehouse's share,
  oldest week first, and an empty list (not an error) before the migration or the next publish.
- **You do:** `uv run alembic upgrade head`, run `06_publish` in Databricks, then open
  `http://localhost:8000/trend`.
- **Done when:** the tests pass; `/trend` lists about 25 weeks with money lost.

### F2 — The overview around trends
- **Purpose:** let a manager see at a glance whether loss is rising or falling, not just how
  big it is.
- **Builds:** a first card "Lost, last 4 weeks" with the change against the four weeks before
  (an arrow and a colour: up is bad) and a sparkline of the rolling four-week total. The
  all-time card is renamed "Explained by patterns", because it counts only the losses the
  patterns explain. A full-width "Loss over time" chart: one bar per week (the last four darker)
  and a line for the four-week average on one money axis, a crosshair and tooltip per week
  (money, units, average, and the warehouse that lost most), range buttons (8 weeks, 12 weeks,
  all) and a table view. Five cards per row on wide screens, three on medium ones.
- **You do:** `npm run dev` in `dashboard`, open the overview, hover the weeks, try the range
  buttons and the table view, in light and dark mode.
- **Done when:** `npm run build` succeeds; the card's four-week total matches the chart's last
  four bars.

### F3 — Quieter, denser and faster
- **Purpose:** make the dashboard feel like a fast working tool: little explanatory text, more
  data per screen, and no long grey waits.
- **Builds:** speed first. Supabase is about 0.3 seconds away, and each read used four round
  trips (health check, BEGIN, the query, ROLLBACK). Reads now run in autocommit mode, which
  drops BEGIN and ROLLBACK, and `/map`, `/summary` and `/names` share one connection for all
  their queries. Writes keep normal transactions. In the dashboard, `useApi` remembers each
  answer in memory and in sessionStorage, so a revisited or reloaded page paints at once and
  refreshes in the background; panels asking for the same address at once share one request.
  Then the look: the intro paragraphs on the table and map pages go (their one useful fact
  moves to the page description in the top bar), overview panels lose their subtitles, cards
  lose their "See ..." line for a corner arrow on hover, spacing is tighter, and pattern cards
  sit straight on the page.
- **You do:** `npm run dev` in `dashboard`, open each page, then reload one: it should paint at
  once.
- **Done when:** the tests pass; `npm run build` succeeds; `/map` answers in about 3 seconds
  instead of about 11; a reloaded overview shows its numbers within 1.5 seconds.

### F4 — Insights
- **Purpose:** tell a manager in four sentences what changed, where, why, and what to do next,
  so the overview reads as an answer, not only as numbers.
- **Builds:** an insights strip under the cards with up to four sentences: the trend (last four
  weeks against the four before), the warehouse that drove the change, the pattern behind most
  loss there (a transfer route counts at both of its ends; if no pattern touches the warehouse
  the sentence says so), and how many top risks have no investigation, starting with the
  riskiest. Each sentence bolds its numbers, says in a footnote what it was computed from, and
  links to the page with the detail. They are built in `src/insights.js` from data the page
  already loads, with no AI call, so every figure is exact. `npm test` runs its tests with
  Node's built-in test runner (no new package).
- **You do:** `npm test` and `npm run dev` in `dashboard`, then read the overview's insights and
  click one.
- **Done when:** `npm test` passes; `npm run build` succeeds; each sentence's numbers match the
  cards and the chart.

## Phase 24 — Filters and polish: closing the gap with leading dashboards (added after F4)

Phase 23 gave the dashboard trends and insights, but it still shows everything at once. Leading
dashboards let a manager narrow every chart to one slice with a filter bar at the top, let a
click on a chart do the same ("drill-down"), and show loading placeholders shaped like the
content so nothing jumps when data arrives. The first load after the API starts also still
takes 5 to 6 seconds, because opening a connection to Supabase is slow.

| Step | What it builds |
|---|---|
| G1 | a warehouse filter on the overview: every card, insight, chart and list narrows to one warehouse |
| G2 | loading placeholders shaped like the cards and charts, and a database connection opened when the API starts |
| G2b | the API on Supabase's transaction pooler, so it can keep more connections open and load faster |
| G3 | the same filter on the Risks, Losses, Alerts, Patterns and Map pages |
| G3b | the Why insight and the filtered summary stop treating road loss as a warehouse's counted loss |
| G4 | drill-down: clicking a warehouse in a chart or on the map sets the filter |

### G1 — A warehouse filter on the overview
- **Purpose:** let a manager ask "how is Allentown doing?" and have the whole overview answer,
  instead of reading one warehouse out of company-wide numbers.
- **Builds:** a filter bar above the cards ("Warehouse: All warehouses", the browser's own
  drop-down, so it works with the keyboard and on phones), remembered for the tab in
  sessionStorage. `GET /summary` and `GET /alerts` accept `warehouse_id`; in the summary a
  transfer route also counts at the warehouse it arrives at, as the Why insight already does.
  `GET /trend` adds each warehouse's units per week. With a warehouse chosen, the cards, the
  trend chart, the insights ("Where" is left out, since the place is chosen), the alerts feed,
  the top risks and the latest cases are all that warehouse's; "Loss by warehouse" keeps every
  bar and fades the others. Helpers in `src/scope.js` are tested with `npm test`.
- **You do:** `npm run dev` in `dashboard`, choose a warehouse on the overview, check the cards
  and insights, then choose "All warehouses" again.
- **Done when:** the tests pass; `npm run build` succeeds; filtered to Allentown, the trend card
  shows the same four-week total as the unfiltered "Where" insight ($6,950 against $3,670).

### G2 — Loading placeholders, and a warm start
- **Purpose:** make the dashboard feel solid while it loads: no long wait after the API
  starts, and no page jumping as panels fill in.
- **Builds:** the API opens its 5 database connections in the background as it starts (a new
  connection to Supabase takes about 2 seconds, the very first 5 to 7), so the first page load
  finds them ready. Its pool stays at 5 kept open plus 5 for busy moments: Supabase's session
  pooler refuses more than 15 connections from all our programs together, which a test pool
  of 8 showed. A new connection now gives up after 10 seconds, so a full Supabase returns an
  error instead of freezing the API. In the dashboard, loading panels show placeholders shaped
  like their content (chart bars, bar rows, list rows, table rows, pattern cards, the map, the
  insight sentences) at about its height, with colours that stay visible in dark mode; "Latest
  agent cases" no longer says "No cases yet" while it loads.
- **You do:** restart the API, wait a few seconds, open the overview in a fresh browser tab.
- **Done when:** the tests pass; `npm run build` succeeds; the overview's requests finish in
  about 5 seconds after a restart, not about 15.

### G2b — The API on Supabase's transaction pooler
- **Purpose:** make every overview load fast, not only the first one. With 5 connections kept
  open, the overview's ten or so requests at once still waited about 2 seconds for each extra
  connection; more could not be kept open, because the session pooler allows 15 in all.
- **Builds:** an optional `SUPABASE_API_DB_URL` that only the API reads: the same URI as
  `SUPABASE_DB_URL` with port 6543, Supabase's transaction pooler, which lends a real database
  connection only while one statement or transaction runs, so it allows far more clients.
  Through it the API keeps 10 connections open (plus 5 for busy moments); without it nothing
  changes. psycopg's prepared statements are switched off for the API, because the next
  query may get a different database connection. The start-up warm-up now checks each
  connection in autocommit mode, so it never holds a transaction open.
- **You do:** add `SUPABASE_API_DB_URL` to `.env` (copy `SUPABASE_DB_URL`, change `:5432` to
  `:6543`), restart the API, and open the overview.
- **Done when:** the tests pass; the overview's requests finish in about 3 seconds, after a
  restart and on later loads.

### G3 — The warehouse filter on every page it fits
- **Purpose:** keep the manager's question ("how is Allentown doing?") as they move between
  pages, instead of only on the overview.
- **Builds:** the filter moves into the top bar, on the overview, map, alerts, risks, patterns
  and losses pages (agent activity and Ask cover every warehouse, so they do not show it). On
  narrow screens it wraps onto its own row. The table pages ask the API for that warehouse's
  rows; `GET /findings?warehouse_id=` now also lists a transfer route at the warehouse it
  arrives at, as `/summary` does, so the Patterns page shows the route into Allentown. The map
  opens on the chosen warehouse and fades the other pins, keeping them for the routes. A page
  with nothing at that warehouse says so ("No alerts at Allentown") with a "Show all
  warehouses" button.
- **Not changed:** the overview's "Loss by warehouse" chart. Its grey Allentown bar is right:
  that loss is the hidden insider scenario (S5), which no pattern explains by design.
- **You do:** `npm run dev` in `dashboard`, choose a warehouse, and visit each page.
- **Done when:** the tests pass; `npm run build` succeeds; filtered to Allentown, every row on
  the risks, alerts and losses pages is at Allentown.

### G3b — Road loss is not a warehouse's counted loss
- **Purpose:** stop the overview giving a wrong reason. Filtered to Allentown, the Why insight
  said its loss came mostly from transfers arriving short from Memphis. But transfers record
  the units that arrived, so stock lost on the road never appears in Allentown's counts; most
  of Allentown's counted loss ($23,206) has no pattern at all (the hidden insider scenario).
- **Builds:** the Why insight now explains a warehouse's counted loss: its patterns found
  inside it and its unexplained shortfalls ("At Allentown, most loss has no detected pattern
  yet: $23,206 in unexplained shortfalls."), and adds any road loss as a separate sentence
  ("Separately, transfers from Memphis lost $13,431 on the road."). When most loss is
  unexplained it links to the Losses page. A filtered `/summary` counts a route only at the
  warehouse it leaves, as the "Loss by warehouse" chart does; G1 had also counted it where it
  arrives. The Patterns page still lists the route at both ends, because it is involved there.
- **You do:** `npm run dev` in `dashboard`, filter the overview to Allentown, then Memphis.
- **Done when:** the tests pass; filtered to Allentown, "Explained by patterns" shows $0 and
  the Why insight names the unexplained $23,206 and the road loss separately.

### G4 — Drill-down
- **Purpose:** let a manager go from "which warehouse looks bad?" to "show me only that one" in
  one click, the way leading dashboards do, instead of finding it in the filter's list.
- **Builds:** in the overview's "Loss by warehouse" chart, clicking a warehouse's name or bar
  sets the warehouse filter, and clicking it again shows all warehouses; the names are
  buttons, so the keyboard can do the same, and the tooltip says what a click will do. On the
  map a pin click still only opens the warehouse's panel (people click pins to look around);
  the panel gets a "Show only Dallas" button, which becomes "Show all warehouses" once set.
- **You do:** `npm run dev` in `dashboard`, click a warehouse in "Loss by warehouse", then
  click it again; on the map, use the panel's button.
- **Done when:** `npm test` passes; `npm run build` succeeds; one click narrows the overview
  to that warehouse and a second click undoes it.

## Phase 25 — Midnight glass: a redesign in the style the user chose (added after G4)

The dashboard works, but its quiet grey look did not feel like an advanced analytics product.
The user chose a "midnight glass" style from a reference screenshot: a deep navy page with
soft coloured glows, frosted see-through panels with thin bright edges, blue, violet and green
gradients, and big numbers each with a small chart. The redesign keeps every number honest:
loss going up stays red, and decoration-only charts are replaced by real ones in the same look.

| Step | What it builds |
|---|---|
| H1 | the dark theme becomes midnight glass (colours, glass panels, Inter type) and is the default |
| H2 | the overview's cards get a coloured icon and a small chart each |
| H3 | a donut of loss by pattern beside "Loss over time", whose bars get the glass gradient |
| H4 | a risk funnel, and "Loss by warehouse" and the alerts feed restyled, three across |

### H1 — Colours, glass and type
- **Purpose:** give every page the new look in one step, before any layout changes, so the
  later steps only reshape individual charts and panels.
- **Builds:** new dark-theme colours (navy surfaces, see-through lines, a blue-to-violet
  accent), soft background glows, frosted panels and cards with a gradient edge, glass sidebar
  and top bar, the brand mark and chosen menu item in the blue-to-violet gradient. The pattern
  colours stay the same and were checked again with the palette validator on the navy panel.
  Inter replaces Geist for the interface (Geist Mono stays for numbers and ids). Dark is now
  the default until someone picks a theme; "Follow the computer's setting" is now saved too.
  The light theme only changes font.
- **You do:** `npm run dev` in `dashboard`, open the overview, then try the theme switch.
- **Done when:** `npm test` passes; `npm run build` succeeds; the overview, risks and map pages
  show the glass look in dark mode, and light mode still looks as before.

### H2 — Cards with icons and small charts
- **Purpose:** make the headline cards answer "how bad, and where?" at a glance, as in the
  chosen style, where every big number has a small chart.
- **Builds:** each card's label gets an icon tile in the card's own colour ("tone"); the top
  risk gets a meter filled to its chance of loss, live alerts get one tiny bar per warehouse
  (faded except the one chosen in the filter), and agent cases a bar split into named and
  unknown. In dark mode the trend card's line is orange-red. The icons move to
  `src/icons.jsx` so the sidebar and the cards share them.
- **You do:** `npm run dev` in `dashboard`, look at the cards, then choose a warehouse.
- **Done when:** `npm test` passes; `npm run build` succeeds; every card ends in a chart.

### H3 — Loss by pattern, and a glass "Loss over time"
- **Purpose:** show how the loss happened as one picture, and give the biggest chart the
  new look.
- **Builds:** a "Loss by pattern" donut beside "Loss over time": all the loss found in the
  middle, one slice per pattern plus grey for unexplained (so the ring is all loss, not only
  the explained part), and a legend with each amount and share. It is counted like "Loss by
  warehouse", from the same request, and follows the warehouse filter. Hovering a slice or a
  legend row lights both. In dark mode the weekly bars use a blue-to-violet gradient (the
  last four weeks fully lit) and the average line is white; the chart is 60 px taller so the
  two panels stand level.
- **You do:** `npm run dev` in `dashboard`, hover the donut, then choose Indianapolis.
- **Done when:** `npm test` passes; `npm run build` succeeds; the donut's total matches the
  sum of "Loss by warehouse" ($90,655 for all warehouses).

### H4 — The risk funnel, and the middle row three across
- **Purpose:** answer "how much is there to worry about, and are the agents on it?" in one
  picture, and finish the overview's middle row in the chosen style.
- **Builds:** a "Risk funnel" panel: every product scored, then those at 10%, 20% and 30% risk
  or more (each stage inside the one above, counted in `src/funnel.js`, tested in
  `tests/funnel.test.js`), each with its count and share, and how many of the riskiest the
  agents have investigated. Stage widths follow the square root of the count so the smallest
  stays visible; the exact numbers are always written beside it. The API returns at most
  1,000 scores, so when it returns exactly 1,000 the first stage says "1,000 or more". The
  funnel, "Loss by warehouse" and "Live alerts" now sit three across. The warehouse bars put
  the name and amount above a thin rounded bar; unexplained loss is striped as well as grey
  (also in the legends); the table view runs down, a warehouse's total then its patterns.
  Alerts get a bell tile in place of a dot.
- **You do:** `npm run dev` in `dashboard`, look at the funnel, choose Reno, and try the
  "Table" view of "Loss by warehouse".
- **Done when:** `npm test` passes; `npm run build` succeeds; the funnel shows 1,000, 159,
  64 and 19 for all warehouses.
