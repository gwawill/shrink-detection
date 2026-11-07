"""Tests that the generator, the upload script and the Bronze notebook agree on names (T06)."""

import ast
from dataclasses import replace
from pathlib import Path

import pytest

from shrink.generator import GeneratorConfig, generate
from shrink.pipeline.config import (
    CHECKPOINT_ROOT,
    RAW_TABLES,
    VOLUME_PATH,
    checkpoint_dir,
    source_dir,
    table_name,
)
from shrink.upload.sync import DEFAULT_VOLUME, remote_path_for

REPO = Path(__file__).resolve().parents[2]


def test_every_generated_table_has_a_bronze_table():
    tables = generate(replace(GeneratorConfig(), days=1)).tables()
    assert set(RAW_TABLES) == set(tables)


def test_upload_puts_each_file_where_bronze_reads_it():
    assert DEFAULT_VOLUME == VOLUME_PATH
    for name in RAW_TABLES:
        uploaded_to = f"{DEFAULT_VOLUME}/{remote_path_for(Path(f'{name}.parquet'))}"
        assert uploaded_to.startswith(source_dir(name) + "/")


def test_checkpoints_are_outside_every_source_folder():
    for name in RAW_TABLES:
        assert not checkpoint_dir("bronze", name).startswith(source_dir(name) + "/")
        assert checkpoint_dir("bronze", name).startswith(CHECKPOINT_ROOT + "/")


def test_table_names_use_the_project_schema():
    assert table_name("bronze", "stock_events") == "workspace.shrink_poc.bronze_stock_events"


NOTEBOOKS = sorted((REPO / "databricks").glob("*.py"))


def test_notebooks_exist():
    assert [path.name for path in NOTEBOOKS][:2] == ["01_bronze.py", "02_silver.py"]


@pytest.mark.parametrize("notebook", NOTEBOOKS, ids=lambda path: path.name)
def test_notebook_is_valid_python_and_a_databricks_notebook(notebook):
    source = notebook.read_text(encoding="utf-8")
    assert source.startswith("# Databricks notebook source")
    ast.parse(source)
