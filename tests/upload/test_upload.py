"""Tests for the Volume upload script (T05). A fake client stands in for Databricks."""

import io
import json
from types import SimpleNamespace

import pytest
from databricks.sdk.errors import NotFound

from shrink.upload import plan_uploads, sync_folder

VOLUME = "/Volumes/test/schema/raw"


class FakeFiles:
    """In-memory stand-in for `WorkspaceClient().files`."""

    def __init__(self):
        self.store: dict[str, bytes] = {}
        self.uploads: list[str] = []

    def upload(self, file_path, contents, *, overwrite=None):
        self.store[file_path] = contents.read()
        self.uploads.append(file_path)

    def download(self, file_path):
        if file_path not in self.store:
            raise NotFound(f"{file_path} not found")
        return SimpleNamespace(contents=io.BytesIO(self.store[file_path]))

    def get_metadata(self, file_path):
        if file_path not in self.store:
            raise NotFound(f"{file_path} not found")
        return SimpleNamespace(content_length=len(self.store[file_path]))


@pytest.fixture
def client():
    return SimpleNamespace(files=FakeFiles())


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / "generated"
    folder.mkdir()
    (folder / "products.parquet").write_bytes(b"products v1")
    (folder / "stock_events.parquet").write_bytes(b"events v1")
    (folder / "answer_key.json").write_text('{"scenarios": []}')
    (folder / "notes.txt").write_text("not a data file")
    return folder


def data_uploads(client) -> list[str]:
    """Uploads other than the manifest."""
    return [p for p in client.files.uploads if not p.endswith("_manifest.json")]


def test_plan_skips_only_present_and_unchanged_files():
    plan = plan_uploads(
        local_hashes={"a/a.parquet": "1", "b/b.parquet": "2", "c/c.parquet": "3"},
        manifest={"a/a.parquet": "1", "b/b.parquet": "old", "c/c.parquet": "3"},
        present={"a/a.parquet", "b/b.parquet"},  # c was deleted from the Volume by hand
    )
    assert plan.unchanged == ["a/a.parquet"]
    assert plan.upload == ["b/b.parquet", "c/c.parquet"]


def test_first_run_uploads_every_data_file_into_its_own_folder(client, source):
    plan = sync_folder(client, source, VOLUME)
    assert plan.upload == [
        "answer_key/answer_key.json",
        "products/products.parquet",
        "stock_events/stock_events.parquet",
    ]
    assert client.files.store[f"{VOLUME}/products/products.parquet"] == b"products v1"
    assert not any("notes" in path for path in client.files.store)


def test_second_run_uploads_nothing(client, source):
    sync_folder(client, source, VOLUME)
    client.files.uploads.clear()
    plan = sync_folder(client, source, VOLUME)
    assert plan.upload == []
    assert len(plan.unchanged) == 3
    assert client.files.uploads == []


def test_changed_file_with_the_same_name_is_replaced(client, source):
    sync_folder(client, source, VOLUME)
    client.files.uploads.clear()
    (source / "stock_events.parquet").write_bytes(b"events v2")
    plan = sync_folder(client, source, VOLUME)
    assert plan.upload == ["stock_events/stock_events.parquet"]
    assert data_uploads(client) == [f"{VOLUME}/stock_events/stock_events.parquet"]
    assert client.files.store[f"{VOLUME}/stock_events/stock_events.parquet"] == b"events v2"


def test_file_deleted_from_the_volume_is_sent_again(client, source):
    sync_folder(client, source, VOLUME)
    del client.files.store[f"{VOLUME}/products/products.parquet"]
    plan = sync_folder(client, source, VOLUME)
    assert plan.upload == ["products/products.parquet"]


def test_manifest_records_every_uploaded_file(client, source):
    sync_folder(client, source, VOLUME)
    manifest = json.loads(client.files.store[f"{VOLUME}/_manifest.json"])
    assert set(manifest) == {
        "answer_key/answer_key.json",
        "products/products.parquet",
        "stock_events/stock_events.parquet",
    }


def test_dry_run_uploads_nothing(client, source):
    plan = sync_folder(client, source, VOLUME, dry_run=True)
    assert len(plan.upload) == 3
    assert client.files.uploads == []


def test_missing_source_folder_gives_a_clear_error(client, tmp_path):
    with pytest.raises(FileNotFoundError, match="Run the generator first"):
        sync_folder(client, tmp_path / "nope", VOLUME)


def test_notes_go_up_and_live_events_stay_on_the_pc(client, source):
    (source / "notes").mkdir()
    (source / "notes" / "notes.json").write_text("[]")
    (source / "live").mkdir()
    (source / "live" / "live_events.parquet").write_bytes(b"live")
    plan = sync_folder(client, source, VOLUME)
    assert "notes/notes.json" in plan.upload
    assert not any("live" in path for path in plan.upload)


def test_no_notes_folder_yet_is_fine(client, source):
    plan = sync_folder(client, source, VOLUME)
    assert not any(path.startswith("notes/") for path in plan.upload)


def test_the_brand_file_goes_up_into_its_own_hidden_folder(client, source, tmp_path):
    """T44: the gitignored brand file is uploaded to `_brand/`, so notebooks can use it. Bronze
    skips folders that start with an underscore."""
    brand_file = tmp_path / "brand.local.json"
    brand_file.write_text('{"name": "Acme"}')
    extra = {"_brand/brand.local.json": brand_file}
    sync_folder(client, source, VOLUME, extra=extra)
    assert f"{VOLUME}/_brand/brand.local.json" in data_uploads(client)


def test_a_missing_brand_file_is_simply_skipped(client, source, tmp_path):
    sync_folder(client, source, VOLUME, extra={"_brand/brand.local.json": tmp_path / "none"})
    assert not any("_brand" in path for path in data_uploads(client))
