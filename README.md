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
