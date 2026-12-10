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
def tool() -> Callable[[str], str]:
    """Return the single CLI tool from the todo-axi example."""
    from todo_axi.cli import app

    return app.tool()
