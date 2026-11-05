"""Placeholder test: proves the package installs and imports.

Real tests arrive with the tasks that add real code.
"""

import shrink


def test_package_imports_and_has_version() -> None:
    assert shrink.__version__ == "0.1.0"
