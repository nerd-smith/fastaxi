"""``Response``: output extras a command works out itself, returned beside its data.

A command returns its data, and fastaxi adds the extras itself: the count is
the number of items, and next steps and the empty message come from the
decorator. To set any of them yourself, return a ``Response`` as a second
value. The fields you set replace fastaxi's; the rest keep their defaults::

    from fastaxi import Response

    @app.command(name="list", next_steps=["{bin} view <id>"])
    def list_todos(
        status: str = "open", limit: int = 50
    ) -> tuple[list[Todo], Response]:
        todos = db.query(status)
        return todos[:limit], Response(
            total=len(todos),  # "count: 50 of 213 total"
            summary={"overdue": count_overdue(todos)},
            empty=f"no {status} todos",
        )
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast, get_args, get_origin


@dataclass(frozen=True, kw_only=True)
class Response:
    """Extras for one command result, returned as ``data, Response(...)``.

    Every field is optional; a field left unset keeps fastaxi's default.

    - ``total``: how many items exist in all, when the command returns only
      some of them. Defaults to the number of items returned.
    - ``summary``: precomputed aggregates, shown as extra keys.
    - ``next_steps``: suggested next commands, replacing the decorator's.
      Unlike the decorator's, they are also shown when the list is empty.
    - ``empty``: the message for an empty list, replacing the decorator's.

    Example:
        ```python
        @app.command(name="list", next_steps=["{bin} view <id>"])
        def list_todos(status: str = "open") -> tuple[list[Todo], Response]:
            todos = db.query(status)
            return todos[:50], Response(
                total=len(todos),
                summary={"overdue": 3},
                empty=f"no {status} todos",
            )

        # $ todo list
        # id,title,status
        # ...
        # count: 50 of 213 total
        # overdue: 3
        # help[1]: todo view <id>
        ```
    """

    total: int | None = None
    summary: Mapping[str, object] = field(default_factory=dict[str, object])
    next_steps: Sequence[str] | None = None
    empty: str | None = None


def split_result(result: object) -> tuple[object, Response | None]:
    """``(data, Response)`` -> ``(data, response)``; any other value -> ``(value, None)``."""
    if isinstance(result, tuple):
        items = cast("tuple[object, ...]", result)
        if len(items) == 2 and isinstance(items[1], Response):
            return items[0], items[1]
    return cast(object, result), None


def data_annotation(return_type: Any) -> Any:
    """``tuple[X, Response]`` -> ``X``, so output is planned from the data alone."""
    if get_origin(return_type) is tuple:
        args = get_args(return_type)
        if len(args) == 2 and args[1] is Response:
            return args[0]
    return return_type


@dataclass
class Extras:
    """The extras shown with one result: the decorator's, then the command's ``Response``."""

    total: int | None = None
    summary: dict[str, object] = field(default_factory=dict[str, object])
    # from a Response; shown even for an empty list
    next_steps: list[str] = field(default_factory=list[str])
    # from the decorator; not shown for an empty list
    default_next_steps: list[str] = field(default_factory=list[str])
    empty: str | None = None

    def apply(self, response: Response) -> None:
        """Let the fields ``response`` sets replace the decorator's defaults."""
        if response.total is not None:
            self.total = response.total
        self.summary.update(response.summary)
        if response.next_steps is not None:
            self.default_next_steps = []
            self.next_steps = list(response.next_steps)
        if response.empty is not None:
            self.empty = response.empty

    def steps(self, *, empty: bool = False) -> list[str]:
        """Suggested next commands to show. Decorator defaults are left out when the list is empty."""
        return (
            list(self.next_steps)
            if empty
            else [*self.default_next_steps, *self.next_steps]
        )
