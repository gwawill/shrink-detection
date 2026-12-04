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
  1. Theft of expensive products at one warehouse, mostly on the night shift. *(Revised in
     section 11: one night-shift insider takes a small, steady amount of mixed stock.)*
  2. One employee making many suspicious manual adjustments. *(Revised in section 11: fewer
     fake write-offs, about two to three times the colleagues' rate.)*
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

## 7. A real brand (added after T41)

So far the PoC belongs to an unnamed "sportswear distribution company", with made-up product
names such as "Swift Running Shoes 4". This part lets the PoC carry a real brand's name, logo,
colours and product lines, so it reads like the system it models. The data stays fake; only the
labels change.

The brand lives in one local file that git never sees. Without that file, everything falls back
to a neutral made-up brand, so a fresh checkout still works and the repository itself names no
real company.

- **FR-32 — One brand file.** A brand file holds the company name, a short description of the
  business, the dashboard colours, the warehouse names, and the product lines for each product
  category. Every part of the PoC that shows or writes a company name, a product name or a
  warehouse name reads it from there. If the file is missing, a built-in neutral brand is used.
- **FR-33 — A branded dashboard.** The dashboard header shows the brand's logo and name, and its
  colours follow the brand. The page title uses the brand name. The brand can also pick the
  dashboard's overall look: the original soft style, or an "athletic" style in the manner of
  big sportswear sites (flat black and white, bold uppercase headlines, pill buttons).
- **FR-34 — Branded data and text.** Generated products carry the brand's product-line names
  and a style code, generated warehouses carry the brand's warehouse names, and the agents'
  instructions, the incident notes and the question-box answers name the brand instead of "a
  sportswear distribution company".
- **FR-35 — Names on the dashboard (added after T43).** Wherever the dashboard shows a
  warehouse or product, it shows its name instead of its id, such as "Nike Pegasus 7" for
  P070, including inside texts written by detection, the agents and the question box. The id
  stays available as a tooltip. Products that share a name also show their style code. The
  product and warehouse tables are published to the serving database for this. The ids stay in
  the data, because the agents and the SQL rules work with ids.
- **NFR-18 — The brand stays out of git.** The brand file and the logo image are gitignored,
  like `nike.md`. No committed code, data or test contains the brand's logo, colours or
  product-line names. On Databricks, the brand file reaches
  the notebooks through the Volume upload, not through the Git folder.
- **SC-21 — Same data, new names.** With the brand file in place, the generator gives exactly
  the same events, quantities, prices and planted scenarios as without it (same seed). Only
  product and warehouse names differ. So every detection and model check that passed before
  still passes, with the same numbers.
- **SC-22 — Brand everywhere, or nowhere.** With the brand file, the dashboard, products,
  warehouses, agent runs, incident notes and answers all show the brand. With the file removed,
  they all show the neutral brand, and a search of the tracked files finds none of the brand
  file's product-line names.
- **SC-23 — Every id has its name.** After a publish, every warehouse and product id in the
  findings and risk scores has a name in the serving database, and the dashboard shows it.

## 8. A map of where stock is lost (added after T50)

Location-data companies show their numbers on a map: each site as a dot sized and coloured by
how much happens there, so the busy, weak or risky places stand out at a glance, and a click
on a site opens its details. Shrink is about *where* stock goes missing, so the same view fits:
every warehouse on a map, sized by the money it has lost and coloured by its risk, with the
transfer routes between warehouses drawn as lines and the routes that arrive short in a
warning colour.

The map adds no new kind of data. It uses the warehouses' cities, the findings, the risk scores
and the live alerts that the PoC already has.

- **FR-36 — Warehouse locations.** Every warehouse has a latitude and longitude (its city's),
  set by the generator for the neutral brand and by the brand file for a real brand. They are
  published to the serving database with the warehouse names. Like names, they are labels: the
  events, prices and planted scenarios stay the same (SC-21).
- **FR-37 — Map data.** The API returns, for each warehouse, its location, the money lost in
  its findings, how many findings and live alerts it has, and its highest risk score; and for
  each transfer route between two warehouses, how many transfers arrived short and the units
  lost.
- **FR-38 — The map on the dashboard.** A map section near the top of the dashboard shows each
  warehouse as a dot on a map of the region, sized by money lost and coloured by risk, with the
  transfer routes as lines and short-arriving routes in a warning colour. Clicking a warehouse
  shows its summary: loss, patterns, top risks and live alerts, with names, not ids. The map
  follows the brand's style.
- **NFR-19 — Free map tiles, no key.** The map background comes from a free tile service that
  needs no account or key, with its attribution shown on the map. Without internet the dots,
  lines and summaries still show, on a blank background.
- **SC-24 — Every warehouse in its place.** After a publish, every warehouse with findings or
  risk scores appears on the map at its city, and its dot size and colour match its loss and
  highest risk.
- **SC-25 — The planted route shows.** The planted transfer scenario's route (from the answer
  key) is drawn in the warning colour, and no route without short transfers is.

## 9. Foot traffic around each warehouse (added after T55)

Location-data companies estimate how many people visit a place, from a sample of anonymous
phones scaled up by machine learning. They never know who anyone is, they report trends over
days, weeks and months (never "right now"), and they show nothing for a place with fewer than 50
unique phones. Their industrial products track how busy a site is and rank sites against each
other. The PoC generates fake data of that kind, per warehouse and week, and uses it the way
such data really works: for the whole site, never for a few people.

**Revised after T57.** The first version (T56, T57) also split visits into day, evening and
night shares and planted a night-theft trace. That was dropped: a handful of thieves at night
is far below the 50-phone rule, so real data could never show it. Two uses replace it.

- **FR-39 — Weekly site activity.** The generator writes one row per warehouse per week: the
  estimated visits to the whole site. Visits follow the real work done there (people on shift
  plus drivers for the stock that really moved), with estimation noise, at the scale of a large
  distribution centre, so every week passes the 50-phone rule. It uses its own random numbers,
  so every existing event, scenario and score stays the same.
- **FR-40 — Activity against recorded work.** For each warehouse-week, Gold compares the units
  the books say were handled (received, shipped, transferred) with the site's activity. If the
  paperwork per visit drifts well away from that warehouse's own normal, the records may not
  match what physically happened (for example inflated receipts), and the matching finding cites
  it. Nothing is planted for this: any drift comes from the planted stories themselves, because
  activity follows the stock that really moved while the books record what was written down.
- **FR-41 — Ranking sites.** Like a location-data company's rankings, the warehouses are ranked
  by activity, and by money lost per 1,000 visits, so a busy site is not blamed just for being
  busy. The map panel shows each warehouse's weekly visits, its rank and its loss per 1,000
  visits.
- **NFR-20 — Privacy-shaped data.** No row covers less than one warehouse-week, every week has
  at least 50 estimated visits, and no figure describes or follows a person.
- **SC-26 — Nothing else changes.** With site activity added, events, answer keys and the four
  pattern findings are identical to before.
- **SC-27 — Honest comparisons.** Any activity-against-work evidence is cited only when the
  drift is bigger than that warehouse's normal week-to-week noise, and the ranking's loss per
  1,000 visits adds up to each warehouse's money lost divided by its visits.

## 10. Area crime: context, and a simulated-assumption model experiment (added after D6)

Location-data products offer extra datasets about the area around a place, crime among them.
This part brings in real public crime statistics for each warehouse's city, from the FBI's
free Crime Data Explorer API, and uses them in two clearly separated ways.

1. **Context on the map.** Each warehouse's area property-crime rate, compared with the US
   average, shown as real public data with its source and year. Set against the warehouse's
   own loss per 1,000 visits, it suggests where to look: high loss in a high-crime area points
   to outside theft (fences, guards, cameras); high loss in a low-crime area points inward
   (staff and process).
2. **A simulated-assumption model experiment.** The PoC's losses are generated, and the
   generator knows nothing about crime, so a model could only learn a coincidence from real
   crime figures. To make the experiment honest, the generator adopts one stated assumption:
   **higher area crime means more break-ins.** On a few rare nights, outsiders break into a
   warehouse and take several cartons of stock; a city with more crime gets more of these
   nights. A check then asks whether the area crime figure helps forecast which warehouses
   have break-ins. The result shows the pipeline from outside data to a forecast works; it does
   not prove that crime causes shrink, because the link was put there on purpose.

   **Why break-ins, not small nightly thefts (revised after T64).** T64 first planted a unit or
   two taken by outsiders on many nights at every warehouse. A realism review rejected it: that
   is how shoplifting works in a shop, not how outsiders hit a fenced, alarmed distribution
   centre. Real outside crime against warehouses is rare and large (break-ins, pallet and
   trailer theft), and its hotspots follow place: Dallas and Memphis are named cargo-theft
   hotspots. Inside a warehouse, most loss comes from staff and process, not outsiders. A
   break-in is also usually discovered the next morning, so it leaves a security note as well
   as a gap at the counts. Because break-ins are rare, they cannot be forecast product by
   product; the experiment is about sites instead.

- **FR-42 — Area crime rates.** A script, run once, asks the FBI Crime Data Explorer API for
  each generator city's police department and its property-crime rate per 100,000 people for
  the latest full year, plus the US rate, and saves them with the source, year and population
  coverage in a file in the repository. The dashboard and pipeline never call the API.
- **FR-43 — Crime on the map.** `/map` gives each warehouse its area crime rate and its ratio
  to the US rate; the warehouse panel shows them as context with the source and year, and an
  "outside or inside?" reading that sets the area crime level against the warehouse's loss per
  1,000 visits.
- **FR-44 — Background outside theft (simulated assumption).** *Built in T64, then replaced
  by FR-46 after the realism review.* The generator plants a small, steady loss of unrecorded
  outside theft at every warehouse, scaled by its area crime ratio, as scenario S6.
- **FR-45 — The model experiment.** *Replaced by FR-47: the product-level risk model cannot
  learn from rare break-ins.* `05_risk_model` trains with and without the area crime feature.
- **FR-46 — Break-ins (simulated assumption).** S6 becomes break-ins. On rare nights, outsiders
  break into a warehouse and take several cartons of one to three popular ordinary products,
  about 20 to 60 units in all (never the expensive products, never S5's, never the shelf's last
  unit). Each warehouse's nightly chance is a base chance times its area crime ratio, set so a
  city at the US rate gets about one break-in in 180 days. A city without figures gets none.
  Each break-in is discovered the next morning: the generator writes a short security note
  (date, warehouse, signs of entry; no unit counts, which only the counts reveal), and the
  counts show one large, sudden gap. It is planted after the main simulation with its own
  random numbers, so S1 to S5 stay unchanged, and its answer key is part of the public answer
  key, so the gap checks count it as planted.
- **FR-47 — The site-level check.** On the history, the check compares two forecasts of each
  warehouse's break-ins in the last part of the history, both fitted on the earlier part: one
  that treats every warehouse the same, and one that scales by area crime. It prints and logs
  how far each forecast is from what happened, how many break-ins it rests on, and the
  assumption, and says plainly that five sites and a handful of break-ins make the result weak.
- **NFR-21 — Assumption in the open.** The assumption is written in the generator, the answer
  key, the map label and the model printout. Area crime is never used by detection, findings or
  the agents.
- **SC-28 — Honest context.** Every warehouse whose city has a saved rate shows it with the
  source and year; a city without one shows nothing rather than a guess.
- **SC-29 — Nothing else changes.** With S6 added, S1 to S5 and their answer keys are
  identical to before, the gap checks still pass, and detection's false alarms stay under 10%.
  S6 depends on each warehouse's real city on purpose, so SC-21 (same data, new names) holds
  with S6 switched off; a brand whose warehouses are in cities without figures gets no S6.
- **SC-30 — Break-ins look like break-ins.** Each break-in shows as one large gap at the next
  counts of its products, with a security note for the same night; higher-crime cities get
  more break-ins; none fall in the live days.

## 11. Realistic insider scenarios (added after the realism review)

A realism review of the planted scenarios found that S1 and S2 are the right kinds of loss but
far too loud. S1 takes 542 expensive units at Reno in four months, about 13% of everything those
products move; one employee stealing that much would be caught within weeks. S2 records about
1.2 fake write-offs a day with no days off, roughly ten times an honest colleague, which
triples the warehouse's whole damage rate. Real insider loss is small, steady and hidden among
normal noise.

Both are rebuilt to be quieter, using only the data the generator already makes: the
`employees` table (each employee has one fixed shift), and the employee and shift recorded on
every event. No new tables, columns or event types are added.

Decided and left as they are: S3 (transfer leakage) keeps its known limit that the receiver
records the shortage on arrival, so the loss is not truly hidden; S4 (one dock) and S5 (truck
over-loading) were judged realistic; S6 is the break-ins of section 10. Mis-picks (wrong sizes,
which would also create overages) were considered and not added.

**What insiders take.** Thieves prefer what is easy to hide, carry and resell, not simply the
most expensive thing. So the new S1 and S2 lean towards small, valuable, easy-to-sell items
(shoes and accessories), sometimes take cheaper things, and rarely take bulky equipment. Price
is one factor, not the rule.

**What the data can and cannot show.** Because each employee works one fixed shift every day,
the data can point to a warehouse, a kind of product and, for write-offs, one employee (each
write-off records who made it). It cannot single out one person for S1: the same few people
work every night, and a gap at a count only shows that stock went missing since the last count,
not on which shift. Detection never accuses anyone; it says where to look, and a manager
confirms with cameras or checks.

- **FR-48 — S1, quiet insider theft.** One night-shift employee at W3 takes stock on about one
  in three nights in the window: usually one unit, sometimes two, chosen with a lean towards
  small, easy-to-sell products. They start cautious and take a little more over time. The total
  is roughly 60 to 120 units, about 1 to 2% of those products' flow. Nothing is recorded, so
  only the counts show it. The answer key names the warehouse, shift, employee, products and
  every incident.
- **FR-49 — S2, quiet fake write-offs.** The same evening-shift employee at W2 records fake
  "damage" write-offs only on some of their shifts, at about two to three times the median of
  colleagues at the same warehouse, leaning towards small, easy-to-sell products. Honest damage
  write-offs continue as before, so the fraud hides in a realistic background.
- **FR-50 — Detection for the new S1.** The `expensive_products` pattern is replaced by a
  pattern that finds a warehouse with far more small, repeated, unexplained gaps than the other
  warehouses, and describes their product mix as evidence. It must not explain S5's losses at
  W4 (they stay `unexplained` for the explorer) or S6's single large break-in gaps.
- **FR-51 — Detection for the new S2.** `employee_writeoffs` is retuned so an employee at about
  two to three times colleagues' median is still flagged, and its evidence also compares the
  employee's written-off product mix with colleagues'.
- **NFR-22 — No new data.** The rebuild uses only existing tables, columns and event types.
- **SC-31 — Still found, still few false alarms.** On the full dataset, detection finds the new
  S1 and S2 with the right warehouse (and, for S2, the right employee), S5 stays `unexplained`,
  and false alarms stay under 10%.
- **SC-32 — A believable total.** The run prints the total planted loss as a share of the value
  shipped out (bulk shipments plus store sales); it should fall to roughly 0.1 to 0.5%, down
  from about 0.4% before the rebuild. (Lowered from 0.2% in T69: with quiet S1 and S2 the
  total is about 0.17% with S5, and real distribution centres lose well under half a percent.)
