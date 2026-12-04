"""Shared set-up for the agent tests.

Most agent tests check plumbing (saving runs, budgets, the debate), using fake cases that cite
any step. T73's product-link check would refuse those cases, so it is switched off here unless a
test asks for the `product_link_check` fixture. The check itself is tested in
test_product_link.py.
"""

import pytest

from shrink.agent.tools import InvestigatorTools


@pytest.fixture
def product_link_check():
    """Ask for this fixture to keep T73's product-link check switched on."""


@pytest.fixture(autouse=True)
def _product_link_check_off(request, monkeypatch):
    if "product_link_check" not in request.fixturenames:
        monkeypatch.setattr(
            InvestigatorTools, "check_product_link", lambda self, pattern, evidence: None
        )
