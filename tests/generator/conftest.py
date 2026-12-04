"""Shared fixtures for the generator tests."""

import pytest

from shrink.generator import GeneratorConfig, generate

FULL = GeneratorConfig(plant_hidden=True)  # the dataset the pipeline really runs on


@pytest.fixture(scope="session")
def full():
    """The full dataset, built once for every test that needs it (T67, T68)."""
    return generate(FULL)
