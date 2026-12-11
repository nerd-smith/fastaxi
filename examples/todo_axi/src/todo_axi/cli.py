from __future__ import annotations

from datetime import date
from typing import Annotated

from fastaxi import AXI, AxiError, Depends, Flag, Response

from . import store
from .models import CloseResult, NewTodo, Status, Todo, TodoDetail

todo_axi = AXI(
    "todo-axi",
    description="Track todos for the current project",
    version="0.1.0",
)


def get_today() -> date:
    """Today's date, injected into commands that need a clock.

    Tests call the command directly and pass ``today`` themselves, so this
    provider only runs when the command goes through the CLI.
    """
    return date.today()


@todo_axi.home(next_steps=["{bin} view <id>", "{bin} add --title <title>"])
def home(
    today: Annotated[date, Depends(get_today)],
) -> tuple[list[Todo], Response]:
    """Open todos, with an overdue count."""
    todos = store.query(status=Status.open)
    overdue = sum(1 for t in todos if t.due and t.due < today)
    return todos[:10], Response(
        total=len(todos),
        summary={"overdue": overdue},
    )


@todo_axi.command(name="list", next_steps=["{bin} view <id>"])
def list_todos(
    status: Status = Status.open,
    assignee: Annotated[
        str | None,
        Flag(aliases=["-a"]),
    ] = None,
    limit: int = 50,
) -> tuple[list[Todo], Response]:
    """List todos.

    Args:
        status: Filter by status.
        assignee: Filter by assignee login.
        limit: Maximum rows.

    Examples:
        todo-axi list --status done
        todo-axi list --assignee alice --fields id,title,due
    """
    todos = store.query(status=status, assignee=assignee)
    who = f" assigned to {assignee}" if assignee else ""
    return todos[:limit], Response(
        total=len(todos),
        empty=f"no {status.value} todos{who}",
    )


@todo_axi.command()
def view(id: int) -> TodoDetail:
    """Show one todo with its body and comments.

    Args:
        id: Todo id.

    Examples:
        todo-axi view 42
        todo-axi view 42 --full
    """
    todo = store.get(id)
    if todo is None:
        raise AxiError(f"todo {id} not found", help=["todo-axi list"])
    return todo


@todo_axi.command()
def add(todo: NewTodo) -> TodoDetail:
    """Create a todo.

    Examples:
        todo-axi add --title "Ship v1" --due 2026-12-15
    """
    return store.create(todo)


@todo_axi.command()
def close(id: int) -> CloseResult:
    """Mark a todo done. Safe to repeat.

    Args:
        id: Todo id.
    """
    todo = store.get(id)
    if todo is None:
        raise AxiError(f"todo {id} not found", help=["todo-axi list"])
    if todo.status is Status.done:
        return CloseResult(result="already closed", id=id)
    store.close(id)
    return CloseResult(result="closed", id=id)
