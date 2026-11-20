"""Test helpers shared by sitekit tests.

`chris_todo` marks tests for modules Chris implements (spec §15). While the module still
raises NotImplementedError those tests are expected failures, so CI stays green. Any other
error is a real failure. Once a test passes, `strict=True` turns that pass into a failure
too, as a reminder to delete the marker. Run them for real with:

    uv run pytest packages/sitekit/tests/test_geometry.py --runxfail
"""

import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "chris_todo: implemented by Chris (spec §15)")


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if item.get_closest_marker("chris_todo"):
            item.add_marker(
                pytest.mark.xfail(
                    raises=NotImplementedError,
                    strict=True,
                    reason="awaiting Chris's implementation (spec §15)",
                )
            )
