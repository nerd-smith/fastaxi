# Testing

A command is an ordinary function, and `@app.command` returns it unchanged. Import
it, call it, and assert on what it gives back — no subprocess, no argument parsing,
and no rendered output to match against:

```python
from todo_axi.cli import list_todos


def test_list_filters_by_assignee() -> None:
    todos, response = list_todos(assignee="alice")
    assert [todo.id for todo in todos] == [41, 45]
    assert response.total == 2
```

Test what the command decided, not how fastaxi prints it. Assertions on CSV rows or
TOON keys belong to the framework's own tests; yours are about your data.

## The data and the extras

A command returns its records and may return a `Response` beside them with the extras
it worked out (`total`, `summary`, `empty`, `next_steps`). Both are plain values:

```python
from todo_axi.cli import list_todos


def test_the_limit_applies_to_the_rows_not_the_count() -> None:
    todos, response = list_todos(limit=1)
    assert [todo.id for todo in todos] == [41]
    assert response.total == 3


def test_an_empty_result_says_what_is_missing() -> None:
    todos, response = list_todos(assignee="carol")
    assert todos == []
    assert response.empty == "no open todos assigned to carol"
```

## Expected failures raise

`AxiError` is what a command raises for a problem the caller can fix. In a test it is
just an exception:

```python
import pytest

from fastaxi import AxiError
from todo_axi.cli import view


def test_viewing_a_missing_todo_suggests_listing() -> None:
    with pytest.raises(AxiError) as caught:
        view(99)
    assert caught.value.message == "todo 99 not found"
    assert caught.value.help == ["todo-axi list"]
    assert caught.value.code == 1
```

A parameter that is a Pydantic model is validated the same way it is on the command
line, so bad input raises `ValidationError` before the command body runs:

```python
def test_add_rejects_a_priority_out_of_range() -> None:
    with pytest.raises(ValidationError):
        NewTodo(title="Ship v1", priority=9)
```

## Injected dependencies are arguments

`Depends()` fills a parameter in when the CLI runs. In a test you simply pass it —
which is why the example's clock is injected instead of read from the store:

```python
from datetime import date

from todo_axi.cli import home


def test_home_counts_what_is_overdue() -> None:
    todos, response = home(today=date(2026, 11, 25))
    assert [todo.id for todo in todos] == [41, 42, 45]
    assert response.summary["overdue"] == 1
```

Reach for `app.dependency_overrides` only when you cannot pass the value by hand — a
generator dependency, or something read several levels down — or when the test goes
through the CLI. See [Dependency Injection](dependencies.md).

## Resetting shared state

Commands usually read a store, a cache or a database. Reset it per test so the order
they run in does not matter:

```python
import pytest

from todo_axi import store


@pytest.fixture(autouse=True)
def reset_store() -> None:
    store.reset()
```

## Checking docstrings

Docstrings are the help text and the skill, so drift between a docstring and a
signature is a real bug. `app.check()` reports it without running anything:

```python
def test_docstrings_match_the_signatures() -> None:
    from todo_axi.cli import app

    assert app.check() == ([], [])
```

## Checking the CLI surface

Flags, `--help`, exit codes and the text of an error are fastaxi's job, and fastaxi
tests them once. When you do want to check what a user sees — a `next_steps` list you
wrote, a custom format — `app.invoke()` runs the CLI in-process and returns `stdout`,
`stderr` and `exit_code`:

```python
def test_unknown_flag_suggests_the_closest_one() -> None:
    from todo_axi.cli import app

    result = app.invoke("list --state done")
    assert result.exit_code == 2
    assert "did you mean --status?" in result.stdout
```

Keep these few. The command's logic is already covered by the tests above, and a test
that re-checks the rendering will break when fastaxi changes its output.
