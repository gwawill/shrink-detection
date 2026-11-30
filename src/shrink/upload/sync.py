"""Decide which files to upload, and upload them.

Layout in the Volume: each file goes into a folder named after it, so every table has its own
folder (which is what the Bronze step reads):

    /Volumes/workspace/shrink_poc/raw/
        _manifest.json                      fingerprints of everything uploaded so far
        stock_events/stock_events.parquet
        products/products.parquet
        answer_key/answer_key.json
        notes/notes.json                    the incident notes, for 08_build_index (T23)
        _hidden/answer_key_hidden.json      the secret S5 answer key, only if planted (T30)
        ...

Only the files directly in the generated folder are uploaded, plus the `notes/` and `hidden/`
subfolders. The `live/` subfolder stays on the PC: its events travel through Kafka instead.

`_hidden/` starts with an underscore like `_checkpoints/`: it is not a table, so Bronze never
loads it, and the agents' SQL tool refuses any path in the Volume, so no agent can read it.
"""

import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

from databricks.sdk.errors import NotFound

from shrink.pipeline.config import VOLUME_PATH

DEFAULT_VOLUME = VOLUME_PATH
MANIFEST_NAME = "_manifest.json"
UPLOAD_SUFFIXES = {".parquet", ".json"}
UPLOAD_SUBFOLDERS = ("notes", "hidden")


@dataclass
class UploadPlan:
    """What a sync run will do. Paths are relative to the Volume."""

    upload: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)


def remote_path_for(local_file: Path) -> str:
    """`stock_events.parquet` goes to `stock_events/stock_events.parquet`; anything in the local
    `hidden/` folder goes to `_hidden/` (T30)."""
    if local_file.parent.name == "hidden":
        return f"_hidden/{local_file.name}"
    return f"{local_file.stem}/{local_file.name}"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def local_files(source: Path) -> dict[str, Path]:
    """Every uploadable file directly in `source` or in one of UPLOAD_SUBFOLDERS, keyed by its
    path in the Volume. A subfolder that does not exist yet (no notes written) is skipped."""
    if not source.is_dir():
        raise FileNotFoundError(f"No folder at {source}. Run the generator first.")
    folders = [source, *(source / name for name in UPLOAD_SUBFOLDERS)]
    return {
        remote_path_for(path): path
        for folder in folders
        if folder.is_dir()
        for path in sorted(folder.iterdir())
        if path.is_file() and path.suffix in UPLOAD_SUFFIXES
    }


def plan_uploads(
    local_hashes: dict[str, str], manifest: dict[str, str], present: set[str]
) -> UploadPlan:
    """A file is skipped only if the Volume still has it and its fingerprint has not changed.

    local_hashes: Volume path -> fingerprint of the local file
    manifest:     Volume path -> fingerprint recorded at the last upload
    present:      Volume paths that really exist in the Volume right now
    """
    plan = UploadPlan()
    for path, digest in sorted(local_hashes.items()):
        if path in present and manifest.get(path) == digest:
            plan.unchanged.append(path)
        else:
            plan.upload.append(path)
    return plan


def sync_folder(
    client,
    source: Path,
    volume: str = DEFAULT_VOLUME,
    dry_run: bool = False,
    extra: dict[str, Path] | None = None,
):
    """Upload new or changed files from `source` into `volume`. Returns the plan it carried out.

    `client` is a `databricks.sdk.WorkspaceClient` (or anything with the same `.files` methods).
    `extra` adds files from elsewhere, by their path in the Volume, such as the brand file
    (T44): {"_brand/brand.local.json": Path("brand.local.json")}. Missing ones are skipped.
    """
    files = local_files(source)
    files.update({remote: path for remote, path in (extra or {}).items() if path.is_file()})
    local_hashes = {path: sha256_of(file) for path, file in files.items()}
    manifest = _read_manifest(client, volume)
    present = {path for path in local_hashes if _exists(client, f"{volume}/{path}")}
    plan = plan_uploads(local_hashes, manifest, present)

    if dry_run:
        return plan

    for path in plan.upload:
        with files[path].open("rb") as handle:
            client.files.upload(f"{volume}/{path}", handle, overwrite=True)
        # Record each file as soon as it is up, so an interrupted run does not resend it.
        manifest[path] = local_hashes[path]
        _write_manifest(client, volume, manifest)
    return plan


def _exists(client, full_path: str) -> bool:
    try:
        client.files.get_metadata(full_path)
        return True
    except NotFound:
        return False


def _read_manifest(client, volume: str) -> dict[str, str]:
    try:
        response = client.files.download(f"{volume}/{MANIFEST_NAME}")
    except NotFound:
        return {}
    return json.loads(response.contents.read().decode("utf-8"))


def _write_manifest(client, volume: str, manifest: dict[str, str]) -> None:
    body = json.dumps(dict(sorted(manifest.items())), indent=2).encode("utf-8")
    client.files.upload(f"{volume}/{MANIFEST_NAME}", io.BytesIO(body), overwrite=True)
