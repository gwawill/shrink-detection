# Shrink Detection PoC

A proof of concept that finds, explains and predicts inventory shrink (stock that goes missing)
using fake warehouse data. What it must do is in [specs/spec.md](specs/spec.md), how it is
built is in [specs/plan.md](specs/plan.md), and the build order is in
[specs/tasks.md](specs/tasks.md).

## Local setup

You need [uv](https://docs.astral.sh/uv/) installed. Then, from the project folder:

```powershell
uv sync                          # creates .venv and installs the exact locked packages
uv run pytest                    # runs the tests
uv run python -m shrink.generator  # writes the fake data into data/generated/
uv run python -m shrink.upload     # sends new or changed files to the Databricks Volume
```

The upload needs the Databricks setup below (it reads the login from `.env`). Add `--dry-run` to
see what it would send without sending anything.

## Databricks Free Edition setup

The Bronze, Silver and Gold pipeline runs on Databricks Free Edition. This is a one-time setup.

### 1. Create the account

Sign up at <https://www.databricks.com/learn/free-edition>. When it finishes, you land in your
workspace. Copy the address from the browser bar up to and including `.com`, for example
`https://dbc-1234abcd-5678.cloud.databricks.com`. This is your **workspace URL**.

### 2. Create a personal access token

A personal access token is a long password that lets tools on your PC act as you.

1. In the workspace, click your profile picture (top right), then **Settings**.
2. Open **Developer**, then next to **Access tokens** click **Manage**.
3. Click **Generate new token**, name it `shrink-poc`, and set a lifetime (90 days is fine).
4. Copy the token now. Databricks shows it only once.

### 3. Save the login details on your PC

Some code in this project runs on your PC and has to log in to Databricks: the upload script
(which sends the generated data files into the Volume) and, later, the live consumer (which
downloads the trained model). The token is how that code proves it is acting for you. Saving it
in a file means the scripts pick it up automatically instead of asking you every time.

All secrets for this project live in a file called `.env` in the project folder. It is listed in
`.gitignore`, so git never commits it.

1. Copy `.env.example` to a new file named `.env` in the same folder.
2. Fill in the two Databricks lines with your own values:

   ```ini
   DATABRICKS_HOST=https://dbc-1234abcd-5678.cloud.databricks.com
   DATABRICKS_TOKEN=dapi0123456789abcdef
   ```

3. Check it works. This should print your Databricks email address:

   ```powershell
   uv run --env-file .env python -c "from databricks.sdk import WorkspaceClient; print(WorkspaceClient().current_user.me().user_name)"
   ```

   `--env-file .env` tells uv to load the settings from `.env` before running the command.

### 4. Create the catalog, schema and Volume

A **catalog** is the top-level container for data, a **schema** is a folder of tables inside
it, and a **Volume** is a folder of plain files inside a schema. Our raw upload files land in the
Volume. They are created by hand in **Catalog Explorer**.

Free Edition does not let you create your own catalog (it fails with "Metastore storage root URL
does not exist"). Instead, we use the catalog it gives you, called `workspace`, and put our own
schema inside it.

1. Click **Catalog** in the left sidebar and open the `workspace` catalog.
2. Create the schema: click **Create schema**, name it `shrink_poc`, and click **Create**.
3. Create the Volume: open the `shrink_poc` schema, click **Create**, then **Volume**. Name it
   `raw`, keep the type as **Managed volume**, and click **Create**.

Our tables are named like `workspace.shrink_poc.bronze_stock_events`, and the Volume's path is
`/Volumes/workspace/shrink_poc/raw`.

### 5. Link the GitHub repo as a Git folder

A **Git folder** is a copy of this GitHub repo inside your Databricks workspace. Code gets to
Databricks by pushing to GitHub and then pulling in the Git folder. The whole repo comes along,
so Databricks notebooks can reuse the tested Python code in `src/shrink/`.

1. If the repo is private, link your GitHub account first: profile picture, **Settings**, then
   **Linked accounts**, then **Add Git credential**. Choose GitHub and follow the sign-in.
2. Click **Workspace** in the left sidebar, open your user folder, then **Create**, then
   **Git folder**.
3. Paste `https://github.com/niceworkerok/shrink-detection.git` (the HTTPS address, not the
   `git@` SSH one), choose GitHub as the provider, and click **Create Git folder**.

After each push, open the Git folder, click the branch name at the top, and click **Pull**
before running anything.

## Supabase setup

Supabase is the always-on Postgres database the API and dashboard read from. This is a one-time
setup.

### 1. Create the project

1. Sign up at <https://supabase.com> and click **New project**.
2. Name it `shrink-poc`, choose a **database password** (save it somewhere safe), pick the region
   closest to you, keep the **Free** plan, and click **Create new project**. It takes a minute or
   two to start.

### 2. Copy the connection string into `.env`

1. In the project, click **Connect** at the top.
2. Choose **Session pooler** (not "Direct connection": the direct one needs IPv6, which many home
   networks do not have). Copy the URI. It looks like
   `postgresql://postgres.abcdefgh:[YOUR-PASSWORD]@aws-0-eu-west-1.pooler.supabase.com:5432/postgres`.
3. Paste it into `.env` as `SUPABASE_DB_URL=...` and replace `[YOUR-PASSWORD]` (including the
   brackets) with your database password. If the password contains `@`, `:`, `/` or `#`, choose a
   simpler password instead; those characters break the address.

### 3. Create the tables

```powershell
uv run alembic upgrade head
```

This creates `findings`, `risk_scores`, `alerts` and `rag_chunks`, and switches on the `vector`
extension. You can see them in Supabase under **Table Editor**.

### 4. Give Databricks the address

Databricks notebooks read the address from a secret, so it never appears in code:

```powershell
uv run python -m shrink.secrets SUPABASE_DB_URL supabase-db-url
```

### 5. Publish

Run `06_publish` in Databricks after `04_detection` and `05_risk_model`.

**Free plan note:** Supabase pauses free projects after about a week without use. If the
database stops answering, open the project in the Supabase dashboard and click **Restore**.

## Aiven Kafka setup

Kafka carries the live stock events. It is hosted on Aiven, so nothing is installed on Windows.
This is a one-time setup.

### 1. Prepare the Kafka service

1. In the Aiven console, open your Kafka service. If **Change plan** offers a **Free** plan,
   switch to it (the project allows free plans only).
2. Turn on password login: **Service settings → Advanced configuration → Configure**, add
   `kafka_authentication_methods.sasl`, set it to **on**, and save.
3. **Topics → Create topic**: name it `stock-events` and keep the defaults.

### 2. Copy the connection details

1. On **Overview → Connection information**, choose **SASL**.
2. Copy the **Service URI** (the SASL one; its port differs from the certificate one), the
   **User** and the **Password** into `.env` as `KAFKA_BOOTSTRAP_SERVERS`, `KAFKA_USERNAME` and
   `KAFKA_PASSWORD`. Set `KAFKA_TOPIC=stock-events`.
3. Download the **CA certificate** and save it as `secrets/ca.pem` in the project folder. The
   `secrets/` folder is gitignored.

### 3. Give Databricks the same details

```powershell
uv run python -m shrink.secrets KAFKA_BOOTSTRAP_SERVERS kafka-bootstrap
uv run python -m shrink.secrets KAFKA_USERNAME kafka-username
uv run python -m shrink.secrets KAFKA_PASSWORD kafka-password
uv run python -m shrink.secrets --from-file secrets/ca.pem kafka-ca
```

### 4. Send events and look at them

```powershell
uv run python -m shrink.streaming.produce --limit 50   # send the next 50 live events
uv run python -m shrink.streaming.peek --max 10        # show the first 10 in the topic
```

The producer remembers where it stopped, so running it again sends the next events. Then run
`07_kafka_check` in Databricks to confirm Databricks can read the topic too.

## Run the API

The API reads Supabase and answers questions; the dashboard (T18) talks to it.

```powershell
uv run uvicorn shrink.api.app:app --reload
```

Then open <http://127.0.0.1:8000/docs> for an interactive page where you can try every endpoint:
`/summary`, `/findings`, `/risk-scores`, `/alerts` and `POST /ask`. The first question takes about
15 seconds because it loads the search model; later ones are faster.

## Run the dashboard

You need [Node.js](https://nodejs.org) (version 20 or newer). Start the API first (see above),
then in a second terminal:

```powershell
cd dashboard
npm install      # first time only
npm run dev
```

Open <http://127.0.0.1:5173>. The dashboard shows the headline numbers, how stock is being lost,
the top risks, live alerts (refreshed every 10 seconds), the products with losses, and a box for
asking questions. To point it at an API somewhere else, create `dashboard/.env` with
`VITE_API_URL=http://that-address:8000`.
