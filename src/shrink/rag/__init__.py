"""Question answering over the shrink data (RAG: retrieval-augmented generation), FR-3 and FR-11.

uv run python -m shrink.rag.write_notes      # Llama 3.3 writes the incident notes (once)
uv run python -m shrink.rag.build_index      # notes + findings -> embeddings in Supabase
uv run python -m shrink.rag.search "..."     # find the closest pieces of text
uv run python -m shrink.rag.check_search     # the T15 check against the planted scenarios
"""
