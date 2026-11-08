"""The web API the dashboard reads from (FR-12). It only reads Supabase (and asks the RAG step
for answers); it never touches Databricks directly.

    uv run uvicorn shrink.api.app:app --reload      # then open http://127.0.0.1:8000/docs
"""
