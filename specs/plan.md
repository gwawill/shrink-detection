# Plan — Shrink Detection PoC

This file says **how** we will build what `spec.md` asks for: which tools, where each part runs,
and how data moves between them. Requirement IDs (`FR-…`, `NFR-…`) point back to `spec.md`.

---

## 1. The big picture

The work is split across four places.

- **Your Windows PC** runs everything that needs to be interactive: the data generator, the
  Kafka producer, live scoring, question answering, the API and the dashboard.
- **Aiven** (in the cloud) hosts Kafka, the live stream of stock events.
- **Databricks Free Edition** (in the cloud) runs the heavy data work: Bronze, Silver and Gold,
  detection, and model training.
- **Supabase** (in the cloud) is the serving database: the always-on Postgres database that the
  API and dashboard read from. It holds finished results, live alerts and the RAG search index.

```
 YOUR WINDOWS PC                                    CLOUD
 ───────────────                                    ─────
 Data generator ──► history files ────upload────►  Databricks Volume ───────┐
                                                                            │
 Kafka producer ─────────send events───────────►  Aiven Kafka topic ────────┤ Bronze reads the
                                                        │                   │ topic directly
 Live consumer ◄─────────read events────────────────────┘                   ▼
   │ scores each event with                        Bronze ─► Silver ─► Gold (Delta tables)
   │ a local copy of the model ◄────download────   MLflow `champion` model
   │                                               Detection + risk model training
   │                                                                        │
   │                                                          publish results
   │                                                                        ▼
   └────────────────write alerts──────────────────►  Supabase Postgres
                                                     results, alerts, pgvector index
 FastAPI ◄──────────────────read───────────────────────────┘
   ▲   ▲
   │   └── RAG: search in Supabase + Llama 3.3 on Databricks
 React dashboard
```

## 2. How the PC and the clouds connect

1. **History files go up.** The generator writes history files, and a Python script uploads them
   into a Databricks Volume (a folder of files inside Databricks). Bronze loads them from there.
2. **Live events go through Aiven.** The producer on your PC sends events to a topic on Aiven.
   Two readers use that topic. The live consumer on your PC scores each event, and Bronze on
   Databricks reads the same topic with Spark Structured Streaming. Each reader is in its own
   consumer group, so both see every event and neither takes events away from the other.
3. **The model comes down.** The live consumer downloads the approved model from Databricks MLflow
   once at start-up, then scores every event locally. This is fast and needs no cloud call per
   event (SC-4).
4. **Results are published to Supabase.** After detection and training, a publish step copies
   the small finished tables (findings and risk scores) from Databricks into Supabase. The live
   consumer writes its alerts straight into Supabase. The API only ever reads Supabase, so the
   dashboard is fast and never has to wake up Databricks.
5. **The pipeline runs on a timer (T21).** Two Databricks Jobs run the notebooks with nobody
   clicking: a daily Job (Bronze to detection, then publish) and a weekly Job (retrain, then
   publish). Building the search index stays a PC command.

**Fallbacks.** Free Edition may limit which internet addresses its compute can reach. We test
this early, before building on it.

- If Databricks cannot reach **Aiven** (tested in T13), the live consumer also saves events in
  small batches and the upload script sends them to the Volume, so Bronze loads them as files.
- If Databricks cannot reach **Supabase** (tested in T12), a script on your PC does the publish
  step instead: it reads the results from Databricks with the SQL connector and writes them to
  Supabase.

## 3. Tools, and why each one

| Part | Tool | Runs on | Why this one |
|---|---|---|---|
| Language | Python 3.12 | PC and Databricks | One language everywhere |
| Local packages | `uv` | PC | Fast installer that also manages the virtual environment |
| Fake data | Python + Faker + NumPy | PC | Simple, seeded, re-runnable (NFR-4) |
| Pipeline | PySpark + Delta Lake | Databricks | Required by NFR-2 |
| Moving code to Databricks | Databricks Git folder (linked to GitHub) | Databricks | Push, then pull; brings `src/shrink/` along |
| Reaching Databricks from PC | `databricks-sdk` | PC | Official Python library; installs with uv |
| Detection rules | PySpark | Databricks | Runs right next to the Gold tables |
| Unusual patterns | scikit-learn Isolation Forest + rules | Databricks | Easy to explain; no labels needed |
| Risk model | LightGBM | Databricks | Strong on table data, fast, small |
| Model tracking | MLflow (built into Databricks) | Databricks | Records runs and approved versions (FR-9) |
| Live stream | Apache Kafka on Aiven (free plan) | Cloud | Hosted, so nothing to install or run on Windows |
| Kafka from Python | `confluent-kafka` | PC | Well-supported Python client |
| Kafka from Databricks | Spark Structured Streaming | Databricks | Built into Spark; reads Kafka topics |
| Serving database | Supabase Postgres (free plan) | Cloud | Always on, fast reads, standard SQL |
| Database from Python | SQLAlchemy + `psycopg` | PC | Standard Python way to use SQL databases |
| Schema changes | Alembic | PC | Keeps the Supabase tables versioned in git |
| Search index for RAG | pgvector (inside Supabase) | Cloud | Search by meaning in the same database |
| Embeddings | `fastembed` with `BAAI/bge-small-en-v1.5` (384 numbers) | PC | Free, runs offline, no PyTorch download |
| Language model | Llama 3.3 70B (`databricks-meta-llama-3-3-70b-instruct`) | Databricks | Free Edition model; same login as the rest of Databricks |
| API | FastAPI | PC | Simple, typed, auto-generated docs page |
| Dashboard | React + Vite | PC | Fast local dev server; Node.js only |
| Tests and style | pytest + ruff | PC | Standard Python testing and linting |

Short meanings for the less obvious ones:

- **Topic** is a named channel in Kafka. Producers write events to it, consumers read from it.
- **Consumer group** is a name a reader uses so Kafka remembers how far it has read. Two
  different groups each get their own full copy of the stream.
- **Structured Streaming** is Spark's way of treating a live stream like a table that keeps
  growing. On Free Edition it runs in short bursts that read everything new, then stop.
- **Isolation Forest** finds odd rows by seeing how few random cuts it takes to separate a row
  from the rest. Odd rows separate quickly.
- **LightGBM** builds many small decision trees, each one fixing the mistakes of the ones before.
- **SQLAlchemy** lets Python code talk to a SQL database using Python objects instead of
  hand-written SQL strings everywhere.
- **Alembic** records each change to the database tables as a small script, so the tables can be
  rebuilt the same way on any machine.
- **Embeddings** turn a piece of text into a list of numbers, so that texts with similar meaning
  end up with similar numbers. That is what makes "search by meaning" possible.
- **pgvector** adds a column type to Postgres for storing embeddings, plus a fast "find the
  nearest ones" search.

## 4. Data design

### Fake world (FR-1, FR-2)

- 5 warehouses (`W1` to `W5`), about 200 products (`P001` to `P200`) with prices from cheap to
  expensive, about 40 employees, 3 shifts (day, evening, night), and a few docks per warehouse.
- 180 days of history. A full count happens every 30 days, plus random spot counts of single
  products in between.
- A small amount of honest noise everywhere (a few miscounts), so detection has to separate
  noise from real shrink.
- An answer key file, `answer_key.json`, lists each planted scenario: type, warehouse, products,
  dates, employee, shift or dock, and the units lost.

### Databricks tables

All Databricks tables live in the schema `workspace.shrink_poc`. Free Edition does not allow new
catalogs, so we use its built-in `workspace` catalog. Raw files land in the Volume
`/Volumes/workspace/shrink_poc/raw`.

| Layer | Table | One row is… |
|---|---|---|
| Bronze | `bronze_stock_events` | one raw event, plus load time and source file name |
| Bronze | `bronze_products`, `bronze_warehouses`, `bronze_employees` | one raw reference record |
| Silver | `silver_stock_events` | one cleaned event, with price and warehouse joined in |
| Silver | `silver_quarantine` | one broken event we could not clean, plus the reason |
| Gold | `gold_daily_position` | one warehouse + product + day: expected, counted, gap in units and money |
| Gold | `gold_shrink_findings` | one flagged problem (FR-7 and FR-8): where, when, pattern, size |
| Gold | `gold_risk_scores` | one warehouse + product: risk score for the next period, model version |

### Supabase tables

Supabase holds only small, finished data that the app reads. Big history stays in Databricks.

| Table | One row is… | Written by |
|---|---|---|
| `findings` | one copy of a Gold finding | publish step |
| `risk_scores` | one copy of a Gold risk score | publish step |
| `alerts` | one high-risk live event, with its score and time | live consumer |
| `rag_chunks` | one piece of text, its source, and its embedding | RAG index builder |

### How the expected stock works (FR-7)

For each warehouse and product, a running total over days:

```
expected_today = expected_yesterday
               + received + transferred_in + returned
               - shipped  - transferred_out - sold
               + manual_adjustment
```

On a count day, `gap = expected_today - counted`. After the gap is recorded, expected stock resets
to the counted number, the same way a real business corrects its books after a count.

## 5. Model design (FR-9)

- **What it predicts:** will this warehouse-and-product pair have a shrink gap above a threshold
  at its next count? The score is the probability, from 0 to 1.
- **Inputs (features):** past gaps, how often manual adjustments happen and by how many people,
  transfer mismatches, product price, share of activity on the night shift, and recent sales
  volume.
- **Honest testing:** we train on earlier months and test on later months, never mixed. Mixing
  them would let the model "see the future" and look better than it is.
- **Measure:** precision at top 20 (of the 20 highest scores, how many were real), compared with a
  random baseline (SC-3).
- **Approval:** the best run is registered in MLflow with the alias `champion`. The live consumer
  always loads `champion`.

## 6. Question answering design (FR-11)

1. **Index.** Incident notes, procedure documents and a short text summary of each finding are
   split into chunks, turned into embeddings on your PC, and stored in the `rag_chunks` table in
   Supabase.
2. **Find.** A question is turned into an embedding, and pgvector returns the closest chunks. If
   the question names a warehouse or product, matching rows from `findings` and `risk_scores` are
   added too.
3. **Answer.** The question plus the found material goes to Llama 3.3 on Databricks with an
   instruction:
   answer only from this material, cite the sources, and say "I don't know" if it is not there.

## 7. Folder layout

```
ShrinkDetection/
├── CLAUDE.md
├── specs/                   spec.md, plan.md, tasks.md
├── pyproject.toml           Python project settings and packages
├── .env.example             names of the secrets needed, with no real values
├── secrets/                 Aiven certificate files (gitignored)
├── src/shrink/
│   ├── generator/           fake world, events, notes, answer key
│   ├── shared/              expected-stock logic shared by tests and pipeline
│   ├── upload/              sends files to the Databricks Volume
│   ├── db/                  SQLAlchemy models and the Supabase connection
│   ├── streaming/           Kafka producer and consumer, live scoring
│   ├── rag/                 build index, find, answer
│   └── api/                 FastAPI app
├── migrations/              Alembic scripts for the Supabase tables
├── databricks/              notebooks and jobs that run in Databricks
│   ├── 01_bronze.py
│   ├── 02_silver.py
│   ├── 03_gold.py
│   ├── 04_detection.py
│   ├── 05_risk_model.py
│   └── 06_publish.py
├── dashboard/               React + Vite app
├── tests/                   pytest tests
└── data/                    generated files (gitignored)
```

## 8. Risks and how we handle them

- **Free Edition limits.** Free Edition only has serverless compute and has usage quotas. We keep
  the data small (thousands of rows per day, not millions) and confirm the exact limits in task
  T03. If a feature we planned on is missing, we stop and decide together.
- **Databricks reaching Aiven and Supabase.** Free Edition may block outgoing connections to some
  addresses. T12 and T13 test this first, and section 2 lists a fallback for each.
- **Aiven free plan limits.** The free Kafka plan has caps on things like topics, throughput and
  how long messages are kept. We confirm them in T13 and keep the live event rate low.
- **Supabase free plan pausing.** Free Supabase projects pause after about a week without use.
  Before a demo, check the project is awake in the Supabase dashboard. The README will say how.
- **Secrets.** Aiven needs connection details and certificate files, and Supabase needs a
  database password. They live in `.env` and a gitignored `secrets/` folder on your PC, and in a
  Databricks secret scope (Databricks' safe place for passwords) on the cloud side (NFR-5).
- **Language model limits.** Free Edition's hosted models have usage limits. We keep the found
  material short, and write the incident notes once and save them (NFR-3).
- **Testing Spark code locally.** We do not run Spark on your PC, because Spark on Windows is
  fragile. Instead, the core logic lives in plain Python in `src/shrink/shared/` and is tested
  with pytest. The Databricks notebooks call the same logic or mirror it, and we check them by
  running them on Databricks.

## 9. Open decisions

These are decided in the task that needs them, not now:

- ~~Whether Databricks publishes to Supabase directly or the PC script does it~~
  Decided in T12: Databricks reaches Supabase, so `06_publish` publishes directly.
- Whether Bronze reads Aiven directly or uses the file fallback (decided in T13, by testing).
- ~~The exact Claude model for answers~~ Decided in T15: no Claude API key is available, so
  answers use Llama 3.3 70B hosted on Databricks Free Edition.
