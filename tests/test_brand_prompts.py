"""Tests for the brand in prompts and on Databricks (T44: FR-34, NFR-18, SC-22)."""

import json

from shrink import brand as brand_module
from shrink.agent import discover, investigate, sql, team
from shrink.brand import NEUTRAL, load_brand
from shrink.rag import answer, notes


def test_every_prompt_names_the_business_from_the_brand():
    company = load_brand().description  # whatever brand this PC has
    prompts = {
        "investigator": investigate.INSTRUCTIONS,
        "explorer": discover.INSTRUCTIONS,
        "analyst": sql.ANALYST_INSTRUCTIONS,
        "specialist": team.specialist_instructions("theft"),
        "coordinator": team.COORDINATOR_INSTRUCTIONS,
        "answers": answer.ANSWER_SYSTEM,
        "incident notes": notes.INCIDENT_SYSTEM,
        "procedures": notes.PROCEDURE_SYSTEM,
    }
    for name, prompt in prompts.items():
        assert company in prompt, f"the {name} prompt does not name the brand"


def test_no_prompt_hard_codes_the_neutral_wording():
    """The neutral words may only come from the brand, never be typed into a prompt."""
    for module in (investigate, discover, sql, team, answer, notes):
        source = open(module.__file__, encoding="utf-8").read()
        assert NEUTRAL.description not in source, f"{module.__name__} hard-codes the company"


def test_databricks_finds_the_brand_in_the_volume(tmp_path, monkeypatch):
    """On Databricks the gitignored file is missing from the Git folder, so the loader falls
    back to the copy the upload put in the Volume."""
    volume_copy = tmp_path / "brand.local.json"
    volume_copy.write_text(json.dumps({"name": "Acme", "description": "Acme, a shoe company"}))
    monkeypatch.setattr(brand_module, "BRAND_FILE", tmp_path / "not-in-git-folder.json")
    monkeypatch.setattr(brand_module, "VOLUME_BRAND_FILE", volume_copy)
    assert load_brand().description == "Acme, a shoe company"


def test_the_project_file_wins_over_the_volume_copy(tmp_path, monkeypatch):
    local = tmp_path / "local.json"
    local.write_text(json.dumps({"name": "Local"}))
    volume_copy = tmp_path / "volume.json"
    volume_copy.write_text(json.dumps({"name": "Volume"}))
    monkeypatch.setattr(brand_module, "BRAND_FILE", local)
    monkeypatch.setattr(brand_module, "VOLUME_BRAND_FILE", volume_copy)
    assert load_brand().name == "Local"


def test_neither_file_gives_the_neutral_brand(tmp_path, monkeypatch):
    monkeypatch.setattr(brand_module, "BRAND_FILE", tmp_path / "a.json")
    monkeypatch.setattr(brand_module, "VOLUME_BRAND_FILE", tmp_path / "b.json")
    assert load_brand() == NEUTRAL
