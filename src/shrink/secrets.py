"""Copy a secret from `.env` (or a file) into the Databricks secret scope, without printing it.

Databricks notebooks read passwords from a "secret scope" (a locked box of named values) so they
never appear in code. Databricks has no screen for adding secrets, so this uses its API.

    uv run python -m shrink.secrets SUPABASE_DB_URL supabase-db-url
    uv run python -m shrink.secrets --from-file secrets/ca.pem kafka-ca

The first copies the value of SUPABASE_DB_URL from .env; the second copies the whole content of
a file. Both go into the scope `shrink-poc`, and notebooks read them with
`dbutils.secrets.get(scope="shrink-poc", key="...")`.
"""

import argparse
import os
from pathlib import Path

from databricks.sdk import WorkspaceClient
from dotenv import load_dotenv

SCOPE = "shrink-poc"


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Copy a value into Databricks secrets.")
    parser.add_argument("source", help="a variable in .env (or a file, with --from-file)")
    parser.add_argument("key", help="name to store it under, e.g. supabase-db-url")
    parser.add_argument("--from-file", action="store_true", help="copy a file's content")
    args = parser.parse_args(argv)

    load_dotenv()
    if args.from_file:
        path = Path(args.source)
        if not path.is_file():
            raise SystemExit(f"No file at {path}.")
        value = path.read_text(encoding="utf-8").strip()
    else:
        value = os.environ.get(args.source, "").strip()
    if not value:
        raise SystemExit(f"{args.source} is empty; fill it in first.")

    client = WorkspaceClient()
    if SCOPE not in {scope.name for scope in client.secrets.list_scopes()}:
        client.secrets.create_scope(scope=SCOPE)
        print(f"Created secret scope {SCOPE!r}.")
    client.secrets.put_secret(scope=SCOPE, key=args.key, string_value=value)
    print(f"Saved {args.source} as secret {SCOPE}/{args.key} ({len(value)} characters).")


if __name__ == "__main__":
    main()
