"""Upload generated data files into the Databricks Volume (plan section 2, point 1).

Safe to run again and again: a manifest in the Volume remembers the SHA-256 fingerprint of every
file uploaded so far, and only new or changed files are sent.

From the command line: `uv run python -m shrink.upload --help`.
"""

from shrink.upload.sync import DEFAULT_VOLUME, UploadPlan, plan_uploads, sync_folder

__all__ = ["DEFAULT_VOLUME", "UploadPlan", "plan_uploads", "sync_folder"]
