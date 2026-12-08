import sys
from collections.abc import Callable
from pathlib import Path

import pytest

sys.path.insert(
    0,
    str(Path(__file__).resolve().parents[1] / "examples" / "todo_axi" / "src"),
)


@pytest.fixture(autouse=True)
def _reset_store():
    from todo_axi import store

    store.reset()
    yield


@pytest.fixture()
def tools() -> list[Callable[..., str]]:
    """Return the tools list from the todo-axi example."""
    from todo_axi.cli import app

    return app.tools()


@pytest.fixture()
def view_tool(tools: list[Callable[..., str]]) -> Callable[..., str]:
    """The ``todo_axi_view`` tool extracted from the full tools list."""
    for t in tools:
        if t.__name__ == "todo_axi_view":
            return t
    raise RuntimeError("todo_axi_view tool not found")
