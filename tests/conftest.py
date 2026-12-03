import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples" / "todo_axi" / "src"))


@pytest.fixture(autouse=True)
def _reset_store():
    from todo_axi import store

    store.reset()
    yield
