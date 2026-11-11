# Databricks notebook source
# MAGIC %md
# MAGIC # 08 Build index: refresh the question box's search index
# MAGIC
# MAGIC The question box searches the Supabase table `rag_chunks`: the incident notes plus one
# MAGIC sentence per finding, each turned into 384 numbers (an embedding). `06_publish` has just
# MAGIC replaced the findings, so this notebook rebuilds `rag_chunks` from them. It runs the same
# MAGIC code as `uv run python -m shrink.rag.build_index` on the PC, so the result is identical.
# MAGIC
# MAGIC As the last task of the daily Job (T23), it means the search always matches the latest
# MAGIC findings without anyone running a command on the PC.
# MAGIC
# MAGIC | Input | From |
# MAGIC |---|---|
# MAGIC | incident notes and procedures | `notes/notes.json` in the Volume (via the upload) |
# MAGIC | findings | Supabase `findings`, as published by `06_publish` |
# MAGIC
# MAGIC The embedding model (`BAAI/bge-small-en-v1.5`, about 130 MB) is downloaded on each run,
# MAGIC because Serverless compute starts fresh every time.
# MAGIC
# MAGIC **How to run:** run `06_publish` first, then attach **Serverless** compute and **Run all**.

# COMMAND ----------

# MAGIC %pip install fastembed==0.9.1 sqlalchemy==2.1.8 "psycopg[binary]==3.2.13" pgvector==0.5.1

# COMMAND ----------

# Installing libraries restarts Python, so the setup comes after the install.
import os
import sys

repo_src = os.path.abspath(os.path.join(os.getcwd(), "..", "src"))
if repo_src not in sys.path:
    sys.path.insert(0, repo_src)

import json
import time

import pandas as pd
from sqlalchemy import select

from shrink.db.connection import make_engine
from shrink.db.models import RagChunk
from shrink.pipeline.config import VOLUME_PATH
from shrink.rag.index import EMBEDDING_MODEL, Embedder, rebuild_index

engine = make_engine(dbutils.secrets.get(scope="shrink-poc", key="supabase-db-url"))

notes_path = f"{VOLUME_PATH}/notes/notes.json"
if not os.path.exists(notes_path):
    raise FileNotFoundError(
        f"No notes at {notes_path}. On the PC run `uv run python -m shrink.rag.write_notes`, "
        "then `uv run python -m shrink.upload`."
    )
with open(notes_path, encoding="utf-8") as handle:
    notes = json.load(handle)
print(f"{len(notes)} notes from {notes_path}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Rebuild and check

# COMMAND ----------

started = time.monotonic()
embedder = Embedder()  # downloads the model on the first use in this session
print(f"Embedding model {EMBEDDING_MODEL} ready in {time.monotonic() - started:.0f}s")

kinds = rebuild_index(engine, notes, embedder)
total = sum(kinds.values())
print(f"Stored {total} chunks in rag_chunks {kinds} in {time.monotonic() - started:.0f}s")

# Read back what is really in Supabase now, and compare it with what should be there.
with engine.connect() as connection:
    stored = pd.DataFrame(
        connection.execute(select(RagChunk.source_type, RagChunk.source_id)).all(),
        columns=["source_type", "source_id"],
    )
finding_ids = set(pd.read_sql_table("findings", engine)["finding_id"])
note_ids = {note["note_id"] for note in notes}

checks = {
    f"rag_chunks has the {total} chunks just built": len(stored) == total,
    f"every one of the {len(finding_ids)} findings in Supabase is searchable": set(
        stored.loc[stored["source_type"] == "finding", "source_id"]
    )
    == finding_ids,
    f"every one of the {len(note_ids)} notes is searchable": set(
        stored.loc[stored["source_type"] != "finding", "source_id"]
    )
    == note_ids,
}
for name, passed in checks.items():
    print(f"{'PASS' if passed else 'FAIL'}  {name}")
assert all(checks.values()), "rag_chunks does not match the findings and notes; see FAIL lines."
