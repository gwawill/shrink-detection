"""Copy a secret from `.env` into the Databricks secret scope, without ever printing it.

Databricks notebooks read passwords from a "secret scope" (a locked box of named values) so they
never appear in code. Databricks has no screen for adding secrets, so this uses its API.

    uv run python -m shrink.secrets SUPABASE_DB_URL supabase-db-url

copies the value of SUPABASE_DB_URL from .env into the scope `shrink-poc` under the key
`supabase-db-url`. Notebooks then read it with
`dbutils.secrets.get(scope="shrink-poc", key="supabase-db-url")`.
"""

import argparse
import os

from databricks.sdk import WorkspaceClient
from dotenv import load_dotenv

SCOPE = "shrink-poc"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Copy a value from .env into Databricks secrets.")
    parser.add_argument("env_name", help="name of the variable in .env, e.g. SUPABASE_DB_URL")
    parser.add_argument("key", help="name to store it under, e.g. supabase-db-url")
    args = parser.parse_args(argv)

    load_dotenv()
    value = os.environ.get(args.env_name, "").strip()
    if not value:
        raise SystemExit(f"{args.env_name} is empty in .env; fill it in first.")

    client = WorkspaceClient()
    if SCOPE not in {scope.name for scope in client.secrets.list_scopes()}:
        client.secrets.create_scope(scope=SCOPE)
        print(f"Created secret scope {SCOPE!r}.")
    client.secrets.put_secret(scope=SCOPE, key=args.key, string_value=value)
    print(f"Saved {args.env_name} as secret {SCOPE}/{args.key} ({len(value)} characters).")


if __name__ == "__main__":
    main()
