# Shrink Detection PoC

A proof of concept that finds, explains and predicts inventory **shrink** (stock that goes
missing) using fake warehouse data with four known problems planted in it. It answers three
questions:

1. **Where** is stock being lost? (Which warehouse and product.)
2. **How** is it being lost? (Theft, a dishonest employee, transfers, a careless dock.)
3. **Where will** it be lost next? (A risk score for every warehouse and product.)

…and lets a manager ask questions in plain English, answered only from the data, with sources.

What it must do is in [specs/spec.md](specs/spec.md), how it is built is in
[specs/plan.md](specs/plan.md), and the build order is in [specs/tasks.md](specs/tasks.md).

```
 YOUR PC                                  CLOUD (all free tiers)
 Generator ── files ──────────────────►  Databricks: Bronze → Silver → Gold → detection,
 Producer ─── live events ─► Aiven Kafka ─► Bronze      risk model (MLflow), publish
 Live consumer ◄── events ──┘     ▲                          │
   └── alerts ─────────────────────────────────────────►  Supabase (Postgres + pgvector)
 FastAPI ◄──────────────── reads ──────────────────────────┘   + Llama 3.3 on Databricks
 React dashboard ◄── API                                         for answers
```

This README has four parts: **A** one-time setup, **B** running the demo from start to finish,
**C** what to do when something goes wrong, and **D** starting over.

---

# Part A — One-time setup

## What you need

| Tool or account | Used for | Cost |
|---|---|---|
| [uv](https://docs.astral.sh/uv/) | Python and its packages | free |
| [Node.js](https://nodejs.org) 20 or newer | the dashboard | free |
| A GitHub copy of this repo | getting code into Databricks | free |
| [Databricks Free Edition](https://www.databricks.com/learn/free-edition) | pipeline, model, Llama 3.3 | free |
| [Supabase](https://supabase.com) | the serving database | free plan |
| [Aiven](https://aiven.io) Kafka | the live event stream | free plan (or trial credits) |

There is no Docker anywhere: everything installs directly on Windows or runs in the cloud.

## A1. The project on your PC

From the project folder:

```powershell
uv sync                  # creates .venv and installs the exact locked packages
uv run pytest            # all tests should pass
copy .env.example .env   # all secrets go in .env, which git never commits
```

## A2. Databricks Free Edition

### Create the account and a token

1. Sign up at <https://www.databricks.com/learn/free-edition>. Copy the browser address up to and
   including `.com`, for example `https://dbc-1234abcd-5678.cloud.databricks.com`. This is your
   **workspace URL**.
2. Profile picture (top right) → **Settings** → **Developer** → next to **Access tokens** click
   **Manage** → **Generate new token**, name it `shrink-poc`, lifetime 90 days. Copy it now:
   Databricks shows it only once. A token is a long password that lets tools on your PC act as
   you (the upload script, the live consumer, the question answering).
3. Fill in `.env`:

   ```ini
   DATABRICKS_HOST=https://dbc-1234abcd-5678.cloud.databricks.com
   DATABRICKS_TOKEN=dapi0123456789abcdef
   ```

4. Check it. This should print your Databricks email address:

   ```powershell
   uv run --env-file .env python -c "from databricks.sdk import WorkspaceClient; print(WorkspaceClient().current_user.me().user_name)"
   ```

### Create the schema and Volume

A **schema** is a folder of tables, and a **Volume** is a folder of plain files inside a schema.
Free Edition does not let you create your own catalog, so we use the built-in `workspace` catalog.

1. **Catalog** (left sidebar) → open `workspace` → **Create schema** → name it `shrink_poc`.
2. Open `shrink_poc` → **Create** → **Volume** → name it `raw`, keep **Managed volume**.

Tables are then named like `workspace.shrink_poc.bronze_stock_events`, and the Volume's path is
`/Volumes/workspace/shrink_poc/raw`.

### Link the GitHub repo as a Git folder

A **Git folder** is a copy of the GitHub repo inside Databricks. Code gets there by pushing to
GitHub and then clicking **Pull**.

1. If the repo is private: profile picture → **Settings** → **Linked accounts** → **Add Git
   credential** → GitHub, and follow the sign-in.
2. **Workspace** → your user folder → **Create** → **Git folder** → paste
   `https://github.com/niceworkerok/shrink-detection.git` (the HTTPS address) → **Create Git
   folder**.

## A3. Supabase

1. Sign up at <https://supabase.com> → **New project**, name `shrink-poc`, choose a database
   password, the nearest region and the **Free** plan.
2. **Connect** (top) → **Session pooler** (not "Direct connection", which needs IPv6) → copy the
   URI into `.env` as `SUPABASE_DB_URL=...`, replacing `[YOUR-PASSWORD]` (and the brackets) with
   your password. Avoid `@ : / #` in the password; they break the address.
3. Create the tables, and give Databricks the address as a secret:

   ```powershell
   uv run alembic upgrade head
   uv run python -m shrink.secrets SUPABASE_DB_URL supabase-db-url
   ```

   `findings`, `risk_scores`, `alerts` and `rag_chunks` now appear in Supabase's **Table
   Editor**.

## A4. Aiven Kafka

1. Open your Kafka service. If **Change plan** offers a **Free** plan, switch to it.
2. **Service settings → Advanced configuration → Configure**: add
   `kafka_authentication_methods.sasl` and set it **on** (password login).
3. **Topics → Create topic**: `stock-events`, default settings.
4. **Overview → Connection information → SASL**: copy the **Service URI**, **User** and
   **Password** into `.env` as `KAFKA_BOOTSTRAP_SERVERS`, `KAFKA_USERNAME`, `KAFKA_PASSWORD`, and
   set `KAFKA_TOPIC=stock-events`. Download the **CA certificate** to `secrets/ca.pem`.
5. Give Databricks the same details:

   ```powershell
   uv run python -m shrink.secrets KAFKA_BOOTSTRAP_SERVERS kafka-bootstrap
   uv run python -m shrink.secrets KAFKA_USERNAME kafka-username
   uv run python -m shrink.secrets KAFKA_PASSWORD kafka-password
   uv run python -m shrink.secrets --from-file secrets/ca.pem kafka-ca
   ```

## A5. The dashboard's packages

```powershell
cd dashboard
npm install
cd ..
```

## A6. (Optional) A read-only login for the agents' SQL tool

The agents can write their own SQL (`run_sql`, T28). Every query is checked before it runs: one
`SELECT`, allowed tables only, no files. As a second wall, queries can run as a **service
principal** (a login for a program, not a person) that is only allowed to read those tables.
Without this step, queries run as you, protected by the check alone.

1. **Settings → Identity and access → Service principals → Manage → Add service principal**,
   name `shrink-sql-reader`. Open it, copy its **Application ID**, and on the **Secrets** tab
   **Generate secret**; copy the secret (it is shown once).
2. **SQL Warehouses → Serverless Starter Warehouse → Permissions**: give `shrink-sql-reader`
   **Can use**.
3. In the **SQL Editor**, replace `<application-id>` and run:

   ```sql
   GRANT USE CATALOG ON CATALOG workspace TO `<application-id>`;
   GRANT USE SCHEMA ON SCHEMA workspace.shrink_poc TO `<application-id>`;
   GRANT SELECT ON TABLE workspace.shrink_poc.silver_stock_events TO `<application-id>`;
   GRANT SELECT ON TABLE workspace.shrink_poc.gold_daily_position TO `<application-id>`;
   GRANT SELECT ON TABLE workspace.shrink_poc.gold_shrink_findings TO `<application-id>`;
   GRANT SELECT ON TABLE workspace.shrink_poc.gold_risk_scores TO `<application-id>`;
   GRANT SELECT ON TABLE workspace.shrink_poc.bronze_products TO `<application-id>`;
   GRANT SELECT ON TABLE workspace.shrink_poc.bronze_warehouses TO `<application-id>`;
   GRANT SELECT ON TABLE workspace.shrink_poc.bronze_employees TO `<application-id>`;
   ```

4. Put the ID and secret in `.env` as `SQL_READER_CLIENT_ID` and `SQL_READER_CLIENT_SECRET`, and
   give Databricks the same:

   ```powershell
   uv run python -m shrink.secrets SQL_READER_CLIENT_ID sql-reader-client-id
   uv run python -m shrink.secrets SQL_READER_CLIENT_SECRET sql-reader-client-secret
   ```

**Check:** `uv run python -m shrink.agent.sql "Which warehouse lost the most money in May 2025?"`
prints "running as read-only service principal" and answers W3.

---

# Part B — Run the demo, start to finish

Do the steps in order. Each one says what you should see. The numbers are for the default seed
(42); small differences in the model's numbers are normal.

## B1. Generate and upload the data (PC)

```powershell
uv run python -m shrink.generator
uv run python -m shrink.upload
```

**Expect:** about 428,000 rows in `stock_events.parquet` (427,362 real events plus a few
hundred duplicates and 30 broken rows, planted for Silver to clean), 17,416 live events in
`data/generated/live/`, and the planted scenarios: S1 quiet night theft at W3 (81 units, a unit
or two on about one night in three), S2 fake write-offs at W2 (37 units, about 2.5 times
colleagues), S3 transfer leakage (209), S4 bad receiving (518), and S6 break-ins (266, a
simulated assumption scaled by area crime). With `--with-hidden`, the secret fifth scenario
adds truck over-loading at W4 (about 200 units; see Part D). The last line prints the planted
loss as a share of the value shipped out: about 0.12%, or 0.17% with S5. Every scenario starts
on its own day and keeps going until the last history day (T37). The upload sends only new or
changed files; running it again uploads nothing.

## B2. Run the pipeline (Databricks)

Open the Git folder, click **Pull**, then open each notebook in `databricks/`, attach
**Serverless** compute, and click **Run all**, in this order. Each one ends with PASS lines.

| Notebook | What it does | Expect |
|---|---|---|
| `01_bronze` | raw files (and any live events) into Bronze tables | 6 Bronze tables; a rerun adds 0 rows |
| `02_silver` | cleans, and merges in the live events from Bronze | 6 × PASS; 428,029 history events plus any live ones; 30 quarantined |
| `03_gold` | daily expected vs counted stock, the gap | 4 × PASS; 180,000 rows (1,000 more per live day); W3 and W5 have the gaps |
| `04_detection` | where (gap rules) and how (patterns) | 5 × PASS; 63 findings, 0 false alarms |
| `05_risk_model` | trains, tracks in MLflow, picks the champion, scores | 4 × PASS; top-20 precision far above random |
| `06_publish` | copies findings and risk scores to Supabase | 2 × PASS: 63 findings, 1,000 risk scores |

`05_risk_model` installs LightGBM first, which restarts Python; that is normal. It also saves the
live scorer's starting snapshot. Always run `06_publish` after `05_risk_model`, so Supabase has
the current champion's scores.

## B3. Build the question-answering index (PC)

```powershell
uv run python -m shrink.rag.write_notes     # once: Llama 3.3 writes 27 incident notes (~2 min)
uv run python -m shrink.upload              # sends notes/notes.json to the Volume, for the daily Job
uv run python -m shrink.rag.build_index     # notes + findings -> embeddings in Supabase
uv run python -m shrink.rag.check_search    # 4 × PASS: a related note in the top 3 each time
uv run python -m shrink.rag.check_answers   # 6 × PASS: right cause with sources, and one "I don't know"
```

Once the daily Job is set up (B6), it rebuilds the index itself every morning, so you only need
`build_index` on the PC after publishing by hand. `write_notes` skips the work if the notes
already exist (`--force` rewrites them); after rewriting them, run the upload again.

## B4. Stream live events (PC, two terminals)

Terminal 1, the live consumer: it downloads the champion model and scores every event.

```powershell
uv run python -m shrink.streaming.consume --idle-timeout 60
```

Wait until it prints **"Joined the stream"** (about 40 seconds), then in terminal 2:

```powershell
uv run python -m shrink.streaming.produce --limit 300 --rate 5
```

**Expect:** the consumer prints an `ALERT` line for each short count or write-off at a high-risk
product, then a summary like `Seconds from Kafka to score: median 0.6, max 4.5` (the target is
under 5). Alerts are saved in Supabase's `alerts` table.

Then run `01_bronze` to `04_detection` in Databricks once more (and `05_risk_model` and
`06_publish` if you want the new days in the risk scores). `01_bronze` reports the new rows in
`bronze_live_events`, and `02_silver` merges them into the history: its summary line shows
`... from history + N live`, where N is every live event sent so far. From then on the live days
count towards expected stock, findings and the next model training, like any other day.

## B5. Open the dashboard (PC, two terminals)

```powershell
uv run uvicorn shrink.api.app:app --reload          # terminal 1: the API
```

```powershell
cd dashboard
npm run dev                                          # terminal 2: the dashboard
```

Open <http://127.0.0.1:5173>. **Expect:** about $186,000 of explained losses across 4 patterns,
the four pattern cards, W3 products at the top of the risks, the live alerts (refreshing every 10
seconds), and the products with losses. Click an example question and **Ask**: the first answer
takes about 15 seconds and lists its sources. The API's own page is <http://127.0.0.1:8000/docs>.

## B6. Run the pipeline on a schedule (Databricks Jobs)

In B2 you click **Run all** on each notebook yourself. A **Databricks Job** does that for you on
a timer: it is a saved list of notebook tasks, each starting only after the one before it
succeeded, plus a schedule. We use two Jobs:

| Job | Tasks, in order | When | Why |
|---|---|---|---|
| `shrink-daily` | `01_bronze` → `02_silver` → `03_gold` → `04_detection` → `06_publish` → `08_build_index` | every day, 06:00 | new events (files and Kafka) become findings in Supabase, and the question box's search index follows them |
| `shrink-weekly` | `05_risk_model` → `06_publish` | Sundays, 07:00 | retrain the model and refresh the risk scores |

The model is trained weekly, not daily, because one extra day changes its 30-day windows very
little, and every training run adds a model version in MLflow.

A Job runs the notebooks exactly as they are in your Git folder at that moment. So after pushing
changes, click **Pull** in the Git folder, as before.

### Create the daily Job

1. Left sidebar → **Jobs & Pipelines** → **Create** → **Job**.
2. Click the name at the top and call it `shrink-daily`.
3. Fill in the first task: **Task name** `bronze`, **Type** Notebook, **Source** Workspace,
   **Path**: click it and pick `databricks/01_bronze` inside your Git folder. **Compute** is
   Serverless (Free Edition's only choice). Click **Create task**.
4. Click **+ Add task** → **Notebook** for each next notebook, and set **Depends on** to the
   task before it. Leave **Run if dependencies** at "All succeeded":

   | Task name | Path | Depends on |
   |---|---|---|
   | `silver` | `databricks/02_silver` | `bronze` |
   | `gold` | `databricks/03_gold` | `silver` |
   | `detection` | `databricks/04_detection` | `gold` |
   | `publish` | `databricks/06_publish` | `detection` |
   | `index` | `databricks/08_build_index` | `publish` |

5. In the panel on the right, **Schedules & Triggers** → **Add trigger** → **Scheduled**: every
   day at 06:00 in your time zone. Click **Save**.
6. In the same panel, **Job notifications** → **Add notification**: your email, ticking
   **Failure**, so a FAIL line in any notebook reaches you as an email.
7. Nothing to do here, just good to know: a Job runs at most one copy of itself at a time
   (**Maximum concurrent runs** is 1 by default), so a slow run is never overlapped by the
   next one. If you want to see it, it is usually under **Advanced settings** in the right
   panel; Free Edition may not show it.

### Create the weekly Job

The same steps, called `shrink-weekly`, with two tasks: `risk_model` (`databricks/05_risk_model`)
and then `publish` (`databricks/06_publish`, depends on `risk_model`). Schedule it weekly on
Sunday at 07:00, after the daily Job has finished.

### Check that it runs on its own

1. On the PC, send some new live events: `uv run python -m shrink.streaming.produce --limit 300`.
2. In `shrink-daily`, edit the schedule to a time about 10 minutes from now. Do not click
   **Run now**: the point is that it starts by itself.
3. When the time comes, the **Runs** tab shows a new run with trigger "Scheduled".

**Expect:** all six tasks green. Click the `silver` task: its summary line shows 300 more live
events than last time. In Supabase's SQL editor, `select max(published_at) from findings;`
shows the time of this run. The `index` task ends with 3 × PASS and a line like
`Stored 92 chunks in rag_chunks {'finding': 63, 'incident_note': 22, 'procedure': 7}`. Then set
the schedule back to 06:00.

What the Jobs do **not** do: write the incident notes (a one-time PC step, B3) or run the live
consumer and producer, which also stay on the PC.

---

# Part C — When something goes wrong

| What you see | Why | What to do |
|---|---|---|
| Supabase connections fail or time out | free projects pause after about a week unused | Supabase dashboard → your project → **Restore**; wait a minute |
| Databricks says the token is invalid | tokens expire (we set 90 days) | make a new token (A2) and update `.env` |
| Kafka connections fail | Aiven service powered off, or trial credits used up | power the service on in Aiven, or switch to the free plan |
| Consumer prints `Scored 0 events` | events were sent before it joined the stream | start the consumer first and wait for "Joined the stream", then produce |
| Notebook: `No module named shrink` | the Git folder is behind GitHub | push, then **Pull** in the Git folder |
| `08_build_index`: "No notes at …/notes/notes.json" | the notes were never uploaded | on the PC: `uv run python -m shrink.rag.write_notes`, then `uv run python -m shrink.upload` |
| Job run failed (email, or a red task in **Runs**) | a notebook stopped on a FAIL line or an error | click the red task to see its output; fix, then **Repair run** reruns only the failed tasks |
| Job runs old code | Jobs use the Git folder as it is now | push, then **Pull** in the Git folder |
| Notebook: Python kernel crashes after `%pip install` | a library version clashes with Databricks' own | keep the versions pinned in the notebook (e.g. psycopg 3.2.13 in `06_publish`) |
| `npm run dev`: port 5173 is already in use | an old dashboard server is still running | close the other terminal, or end the leftover `node.exe` in Task Manager |
| Browser: connection refused at port 5173 | the dashboard server is not running | run `npm run dev` and open <http://127.0.0.1:5173> |
| Dashboard: "Could not reach the API" | the API is not running | start it (B5, terminal 1) |
| scikit-learn version warning on the PC | the model was saved with Databricks' scikit-learn | harmless; the model still loads and predicts |

---

# Part D — Starting over

- **New data:** change the seed (`uv run python -m shrink.generator --seed 7`), upload, and run
  B2 to B4 again. Bronze reloads replaced files and Silver keeps only the newest version.
- **Send the live events again:** `uv run python -m shrink.streaming.produce --from-start`.
- **Plant the secret fifth scenario (T30, T54)** for the discovery agent:
  `uv run python -m shrink.generator --with-hidden`, then upload. Its answer key goes to
  `hidden/` locally and `_hidden/` in the Volume, where no agent tool can read it. Since T54 the
  scenario is **truck over-loading**: one evening-shift loader at W4 puts extra units on
  outgoing trucks for an outside driver and records only the ordered quantity, so later counts
  of 8 mid-priced products come up short (about 145 units over the history). Detection labels
  these losses `unexplained`; the explorer's job is to connect them to the loader.

  Truck over-loading adds no events, so switching it on or off keeps every event id. **But the
  first time after T54**, if your data still has the old return-fraud scenario, the fake returns
  disappear and every later event id shifts, so the live stream must start over completely.
  Otherwise the live days get duplicates or a hole, and 03's gap checks fail on the live days:
  1. **Empty the Kafka topic.** Kafka keeps old messages even after Bronze forgets them. In the
     Aiven console: **Topics** → `stock-events` → delete it, then **Create topic** `stock-events`
     again with default settings.
  2. **Clear Bronze's live copy.** In any Databricks notebook cell:

     ```python
     spark.sql("DROP TABLE IF EXISTS workspace.shrink_poc.bronze_live_events")
     dbutils.fs.rm("/Volumes/workspace/shrink_poc/raw/_checkpoints/bronze_live_events", recurse=True)
     ```

  3. **Run B2** (or the `shrink-daily` Job). Gold now covers the history only.
  4. **Resend the live events from the first one**, in order:
     `uv run python -m shrink.streaming.produce --from-start --limit 2000 --rate 20`. Later
     runs without `--from-start` carry on from there.
- **Forget what Bronze has loaded:** delete the folder `/Volumes/workspace/shrink_poc/raw/_checkpoints`
  in Catalog Explorer and drop the Bronze tables; the next `01_bronze` loads everything again.

## Project layout and checks

```
src/shrink/generator   fake world, events, planted shrink, live days
src/shrink/upload      files -> Databricks Volume
src/shrink/pipeline    shared names, data-quality rules, detection, patterns, model
src/shrink/shared      the expected-stock rule (used locally and in Databricks)
src/shrink/db          Supabase tables, publish; migrations/ holds Alembic scripts
src/shrink/streaming   Kafka producer, live scorer and consumer
src/shrink/rag         incident notes, search index, answers with sources
src/shrink/api         FastAPI backend
databricks/            the notebooks 01 to 07
dashboard/             the React dashboard
tests/                 pytest tests
```

```powershell
uv run pytest            # all tests
uv run ruff check        # code problems
uv run ruff format       # tidy formatting
```
