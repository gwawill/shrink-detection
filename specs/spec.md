# Spec — Shrink Detection PoC

This file says **what** the PoC must do and **how we will know it works**. It does not say which
tools to use; that is in `plan.md`. The build order is in `tasks.md`.

Each requirement has an ID, such as `FR-3`. "FR" means functional requirement (something the
system must do). "NFR" means non-functional requirement (a rule about how it is built, such as
"no Docker"). "SC" means success criterion (a check that proves the PoC works). Tasks in
`tasks.md` point back to these IDs.

---

## 1. The problem in one paragraph

A retailer's system says how much stock each warehouse should have. When people count the shelves,
the real number is often lower. That gap is called shrink. It comes from theft, damage, receiving
and shipping mistakes, wrong scans and data-entry errors. Today, finding the cause is slow, manual
work, and by the time someone finds it the money is gone. This PoC shows that software can find
the gap, explain it, and warn about it before it happens again.

## 2. Who uses it

- **A loss-prevention analyst.** They want a ranked list of the riskiest warehouse-and-product
  pairs, and the reason each one is risky.
- **An operations manager.** They do not write database queries. They want to ask a question in
  plain English and get an answer based on real data.

## 3. What is in scope

The PoC uses **fake data that we generate ourselves**. That data has known problems planted in it
on purpose, so we can check whether the system finds them.

### Data

- **FR-1 — Fake stock events.** Generate realistic stock events for several warehouses and
  products over several months. The event types are: received, shipped, transferred out,
  transferred in, sold, returned, counted, and manual adjustment. Each event records the
  warehouse, the product, the quantity, the time, the employee, the work shift and the dock
  (loading area).
- **FR-2 — Planted shrink.** The generator plants a known set of shrink scenarios and writes an
  answer key that says exactly where and when each one happens. At least these four:
  1. Theft of expensive products at one warehouse, mostly on the night shift.
  2. One employee making many suspicious manual adjustments.
  3. Transfer leakage: one warehouse ships more to another than that warehouse records receiving.
  4. Receiving errors at one dock.
- **FR-3 — Fake incident notes.** Generate short written incident reports and a few standard
  procedure documents. Some notes describe the planted scenarios, some are unrelated noise.

### Pipeline

- **FR-4 — Bronze layer.** Store the raw events exactly as they arrived, plus the time we loaded
  them.
- **FR-5 — Silver layer.** Clean the data: remove duplicates, fix types, drop or flag broken rows,
  and join in product prices and warehouse details.
- **FR-6 — Gold layer.** Build one row per warehouse, per product, per day. Each row has the
  expected stock, the counted stock (on days with a count), the difference in units, and the
  difference in money.

### Detection and prediction

- **FR-7 — Where is it lost?** Calculate expected stock as received minus shipped minus sold plus
  returned, with transfers counted in and out. Flag a warehouse-and-product pair when the gap is
  large, or when a smaller gap keeps repeating.
- **FR-8 — How is it lost?** Look for unusual patterns: manual adjustments clustered on one
  employee, transfer mismatches between two warehouses, losses concentrated on expensive products,
  and losses concentrated on one shift or dock. Each finding says which pattern it matched.
- **FR-9 — Where will it be lost next?** Train a model that gives each warehouse-and-product pair
  a risk score for the next period. Every training run is recorded (settings, data version,
  scores), and one version is marked as the approved one.
- **FR-10 — Live scoring.** New stock events arrive one by one as a live stream. Each one is
  scored with the approved model as it arrives, and high-risk results raise an alert.

### Answers and screens

- **FR-11 — Ask in plain English.** A user can ask a question like "Why is warehouse W3 losing
  stock of product P042?" The answer is written by a language model, but only from data and notes
  the system found first, and it lists those sources.
- **FR-12 — API.** A small web API returns shrink findings, risk scores, alerts and answers to
  questions.
- **FR-13 — Dashboard.** A simple web page shows the top risks, the findings and why they were
  flagged, live alerts, and a box for asking questions.

## 4. What is not in scope

- Real Nike data, or any real company's data.
- Docker, containers and Kubernetes.
- AWS services (Lambda, API Gateway, Cognito, CodePipeline) and Jenkins.
- Logins, user accounts and access control.
- Production hardening such as high availability, scaling tests and monitoring.
- Demand forecasting as a separate product.

## 5. Rules about how it is built

- **NFR-1 — No Docker.** Every local tool installs and runs directly on Windows.
- **NFR-2 — Pipeline on Databricks Free Edition.** Bronze, Silver and Gold use PySpark and Delta
  Lake on Databricks Free Edition.
- **NFR-3 — Free or near-free.** Cloud services use their free tiers (Databricks Free Edition,
  Aiven's free Kafka plan, Supabase's free plan). The language model is one of the chat models
  hosted on Databricks Free Edition, used through the same Databricks login, so it adds no
  account or cost.
- **NFR-4 — Re-runnable.** Running the generator with the same seed (starting number for the
  random choices) gives the same data, so results can be compared between runs.
- **NFR-5 — No secrets in git.** API keys and tokens live in a local `.env` file that is
  gitignored.
- **NFR-6 — Tested logic.** The core calculations (expected stock, the planted-scenario answer
  key, the scoring helpers) have automated tests that run locally.

## 6. How we will know it works

- **SC-1 — Data is believable.** Expected stock matches counted stock everywhere except where we
  planted shrink, give or take a little random noise.
- **SC-2 — Detection finds the plants.** FR-7 and FR-8 together flag all four planted scenarios
  from the answer key, and fewer than 10 percent of their flags are false alarms.
- **SC-3 — The model beats guessing.** Among the 20 warehouse-and-product pairs the model ranks as
  riskiest, clearly more really have shrink in the following period than a random pick of 20
  would.
- **SC-4 — Live path works.** An event sent into the stream gets a risk score in under five
  seconds on a normal laptop.
- **SC-5 — Answers are grounded.** For five test questions about the planted scenarios, the answer
  names the right cause and cites at least one real source.
- **SC-6 — One demo, start to finish.** Following the README from a clean checkout, someone can
  generate data, run the pipeline, train the model, start the stream, and see results on the
  dashboard.
