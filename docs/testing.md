# Testing

`app.invoke()` runs your app in-process and returns stdout, stderr and the exit code separately:

```python
from todo_axi.cli import app

run = app.invoke


def test_list_is_csv() -> None:
    r = run("list --status open")
    assert r.exit_code == 0
    assert r.stdout.splitlines()[0] == "id,title,status,due"
    assert r.stderr.startswith("count:")


def test_unknown_todo() -> None:
    r = run("view 99")
    assert r.exit_code == 1
    assert r.stdout.startswith("error: todo 99 not found")
```

The first `invoke()` also checks your docstrings against the signatures. A docstring that
documents a parameter which no longer exists fails the test, and `AXI(strict_docs=True)` also
fails on parameters without help text.

To share the app between tests, return `app.invoke` from a fixture and
annotate it with `Callable[..., Result]`:

```python
from collections.abc import Callable

import pytest

from fastaxi import Result


@pytest.fixture
def run() -> Callable[..., Result]:
    from todo_axi.cli import app

    return app.invoke
```


## Dependency overrides in tests

Replace production dependencies with fakes for isolation:

```python
def test_list_is_csv(run: Callable[..., Result]) -> None:
    # Swap the real store for a fake one
    fake_store = FakeStore()
    from todo_axi.cli import app

    app.dependency_overrides[real_store_factory] = lambda: fake_store

    r = run("list --status open")
    assert r.exit_code == 0
    ...
```

This works by callable identity or by type key. See [Dependency Injection](dependencies.md).
