"""Optional extras a command can add to its output while it runs.

Commands return plain data. When the extras depend on the data, call these
from inside the command::

    from fastaxi import response

    @app.command(name="list", next_steps=["{bin} view <id>"])
    def list_todos(status: str = "open", limit: int = 50) -> list[Todo]:
        response.total(db.count(status))           # "count: 50 of 213 total"
        response.summary(overdue=db.count_overdue())
        response.empty(f"no {status} todos")       # shown if the list is empty
        return db.query(status, limit)

Static extras can go on the decorator instead: ``next_steps=[...]`` and ``empty="..."``.
"""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field


@dataclass
class Extras:
    total: int | None = None
    summary: dict[str, object] = field(default_factory=dict)
    next_steps: list[str] = field(default_factory=list)  # added while the command ran
    default_next_steps: list[str] = field(default_factory=list)  # from the decorator; not shown for empty lists
    empty: str | None = None

    def steps(self, *, empty: bool = False) -> list[str]:
        return list(self.next_steps) if empty else [*self.default_next_steps, *self.next_steps]


_current: ContextVar[Extras | None] = ContextVar("fastaxi_response", default=None)


def _extras(helper: str) -> Extras:
    extras = _current.get()
    if extras is None:
        raise RuntimeError(f"fastaxi.response.{helper}() can only be called while a command is running")
    return extras


def total(count: int) -> None:
    """How many items exist in all, when the command returns only some of them."""
    _extras("total").total = count


def summary(**values: object) -> None:
    """Precomputed aggregates, shown as extra keys (e.g. ``overdue=3``)."""
    _extras("summary").summary.update(values)


def next_steps(*commands: str) -> None:
    """Suggested next commands. Use ``<placeholders>`` for values only known later."""
    _extras("next_steps").next_steps.extend(commands)


def empty(message: str) -> None:
    """The message to show if the command returns an empty list."""
    _extras("empty").empty = message


@contextmanager
def collecting(defaults: Extras) -> Generator[Extras, None, None]:
    """Used by fastaxi around each command call. Helpers mutate the yielded object."""
    token = _current.set(defaults)
    try:
        yield defaults
    finally:
        _current.reset(token)
