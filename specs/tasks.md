# Tasks — Shrink Detection PoC

This is the build order. **Each task is one step and one commit.** We do them in order, and a task
starts only when you say go. Requirement IDs (`FR-…`, `NFR-…`, `SC-…`) point back to `spec.md`.

"Done when" is the check that must actually pass before the task is reported as finished.
"You do" lists anything only you can do, such as creating an account or pasting a key.

---

## Phase 1 — Local foundation

### T01 — Python project skeleton
- **Builds:** `pyproject.toml`, the `src/shrink/` package, `tests/`, `.env.example`, and the
  `.gitignore` entries for `data/`, `.env`, `secrets/` and the virtual environment. Sets up `uv`, pytest and
  ruff.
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
- **Builds:** a short setup guide in `README.md`, the Databricks CLI configuration (token kept in
  `.env`), and the catalog, schema and Volume. Confirms Free Edition's real limits and settles how
  code gets to Databricks.
- **Covers:** NFR-2, NFR-5
- **You do:** create the Free Edition account and a personal access token, and install the
  Databricks CLI.
- **Done when:** `databricks current-user me` works from your PC, and the Volume exists and is
  empty.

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

## Phase 4 — Live stream

### T12 — Aiven Kafka, the producer, and the Databricks connection test
- **Builds:** a setup guide for the Aiven Kafka service and topic, connection settings in `.env`
  and `secrets/`, a producer that sends fake live events to the topic, and a small Databricks
  test that reads a few events from Aiven. Confirms the free plan's limits.
- **Covers:** FR-10, NFR-3, NFR-5
- **You do:** create the Aiven account and free Kafka service, download its connection files, and
  add the Kafka secrets to a Databricks secret scope.
- **Done when:** the producer sends events and a local test reader shows them arriving, and we
  know for sure whether Databricks can read the topic (this decides the direct path or the
  fallback).

### T13 — Live scoring consumer and streaming into Bronze
- **Builds:** a consumer that downloads the `champion` model once, scores each event, and stores
  alerts above a threshold. Extends Bronze to load live events, either straight from Aiven or
  through the file fallback, depending on the result of T12.
- **Covers:** FR-4, FR-10, plan section 2, points 2 and 3
- **Done when:** an event gets a score in under five seconds (SC-4), and events sent by the
  producer show up in Bronze after the Bronze step runs.

## Phase 5 — Questions in plain English

### T14 — Incident notes and the search index
- **Builds:** the generator for fake incident notes and procedure documents (some about the
  planted scenarios, some noise), plus building the ChromaDB index with local embeddings.
- **Covers:** FR-3, FR-11 (finding part)
- **Done when:** a search for each planted scenario returns a related note among the top three
  results.

### T15 — Answers with the Claude API
- **Builds:** the answer step: find material, call Claude with the "answer only from sources"
  instruction, and return the answer with its sources. Picks the Claude model.
- **Covers:** FR-11, NFR-3
- **You do:** create a Claude API key and put it in `.env`.
- **Done when:** five test questions about the planted scenarios get the right cause with at
  least one real source each (SC-5).

## Phase 6 — API and dashboard

### T16 — FastAPI backend
- **Builds:** endpoints for findings, risk scores, alerts and questions, reading Gold through the
  SQL connector with a short local cache.
- **Covers:** FR-12
- **Done when:** each endpoint returns correct data in tests, and the automatic docs page at
  `/docs` works.

### T17 — React dashboard
- **Builds:** pages for top risks, findings with the reason, live alerts, and a question box.
- **Covers:** FR-13
- **You do:** install Node.js if it is not already installed.
- **Done when:** the dashboard shows real data from the API, and a question asked in the box gets
  an answer.

### T18 — End-to-end demo
- **Builds:** a README walkthrough from a clean checkout to a working dashboard.
- **Covers:** SC-6
- **Done when:** following the README step by step, start to finish, works without extra fixes.
