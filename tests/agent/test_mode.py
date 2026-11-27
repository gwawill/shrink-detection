"""Tests for the one setting that picks the team or the single investigator (T38)."""

import pytest

from shrink.agent.investigate import investigate
from shrink.agent.mode import AGENT_MODE_SETTING, agent_mode, investigator_for, run_kind
from shrink.agent.team import investigate_team


def test_the_team_is_the_default(monkeypatch):
    monkeypatch.delenv(AGENT_MODE_SETTING, raising=False)
    assert agent_mode() == "team"
    assert investigator_for(agent_mode()) is investigate_team


def test_the_setting_can_switch_back_to_single(monkeypatch):
    monkeypatch.setenv(AGENT_MODE_SETTING, " Single ")
    assert agent_mode() == "single"
    assert investigator_for("single") is investigate
    assert run_kind("single") == "investigation" and run_kind("team") == "team_investigation"


def test_an_explicit_mode_beats_the_setting(monkeypatch):
    monkeypatch.setenv(AGENT_MODE_SETTING, "single")
    assert agent_mode("team") == "team"


def test_a_wrong_mode_is_refused(monkeypatch):
    monkeypatch.setenv(AGENT_MODE_SETTING, "crew")
    with pytest.raises(ValueError, match="team or single"):
        agent_mode()
