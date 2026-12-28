"""Machine states to start from. Each test gets its own copy, whatever ran before."""

import bench
import pytest


@pytest.fixture
def fresh_server() -> None:
    """web1 as the provider delivers it."""
    bench.snapshot("load", "fresh")


@pytest.fixture(scope="module")
def shared_fresh_server() -> None:
    """The same, for tests that check nothing was changed."""
    bench.snapshot("load", "fresh")
