"""Shared fixtures: a purpose-built sample AXI, independent of examples/."""

from collections.abc import Callable

import pytest
from sample_app import make_app as build_sample_app

from fastaxi import AXI


@pytest.fixture()
def make_app() -> Callable[[], AXI]:
    """Factory that builds a fresh sample AXI app with its own in-memory store."""
    return build_sample_app


@pytest.fixture()
def sample_app(make_app: Callable[[], AXI]) -> AXI:
    """A fresh sample AXI app with its own in-memory store."""
    return make_app()


@pytest.fixture()
def tool(sample_app: AXI) -> Callable[[str], str]:
    """The sample app exposed as a single agent-framework tool."""
    return sample_app.tool()
