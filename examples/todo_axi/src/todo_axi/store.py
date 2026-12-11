"""In-memory store with seed data, so the example runs without setup."""

from __future__ import annotations

from datetime import UTC, date, datetime

from .models import Comment, NewTodo, Status, Todo, TodoDetail

BODY_42 = (
    "Cover the quickstart, the --fields flag and CSV output.\n"
    "Add a section on hooks so agents pick up the dashboard at session start, "
    "plus a short FAQ comparing TOON with JSON and explaining when CSV is chosen. "
    "Link the AXI principles page and the benchmark study, and include a worked "
    "example of a command that returns a Page with a summary aggregate."
)

_todos: dict[int, TodoDetail] = {}


def reset() -> None:
    """Repopulate the store with the seed todos."""
    _todos.clear()
    for t in (
        TodoDetail(
            id=41,
            title="Fix login redirect",
            status=Status.open,
            due=date(2026, 11, 24),
            assignee="alice",
            priority=1,
        ),
        TodoDetail(
            id=42,
            title="Write docs, examples",
            status=Status.open,
            due=date(2026, 12, 1),
            assignee="bob",
            priority=2,
            body=BODY_42,
            comments=[
                Comment(
                    author="bob",
                    at=datetime(2026, 11, 20, 14, 2, tzinfo=UTC),
                    text="Started on the quickstart",
                ),
                Comment(
                    author="alice",
                    at=datetime(2026, 11, 21, 9, 15, tzinfo=UTC),
                    text="Can we add a TOON primer, too?",
                ),
            ],
        ),
        TodoDetail(
            id=45,
            title="Upgrade pydantic",
            status=Status.open,
            assignee="alice",
        ),
        TodoDetail(
            id=40,
            title="Set up CI",
            status=Status.done,
            assignee="bob",
        ),
    ):
        _todos[t.id] = t


def query(
    *,
    status: Status | None = None,
    assignee: str | None = None,
    limit: int | None = None,
) -> list[Todo]:
    """Return todos matching the filters, ordered by id."""
    rows = [
        Todo.model_validate(t.model_dump(include=set(Todo.model_fields)))
        for t in sorted(_todos.values(), key=lambda t: t.id)
        if (status is None or t.status == status)
        and (assignee is None or t.assignee == assignee)
    ]
    return rows[:limit] if limit is not None else rows


def count(**filters: object) -> int:
    """Return how many todos match the filters."""
    return len(query(**filters))  # type: ignore[arg-type]


def get(id: int) -> TodoDetail | None:
    """Return one todo with its detail, or ``None``."""
    return _todos.get(id)


def create(new: NewTodo) -> TodoDetail:
    """Add a new open todo and return it."""
    todo = TodoDetail(
        id=max(_todos, default=0) + 1,
        status=Status.open,
        **new.model_dump(),
    )
    _todos[todo.id] = todo
    return todo


def close(id: int) -> None:
    """Mark a todo as done."""
    _todos[id] = _todos[id].model_copy(update={"status": Status.done})


reset()
