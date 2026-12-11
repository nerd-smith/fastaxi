"""Metadata markers used inside ``typing.Annotated``.

Model fields::

    id: Annotated[int, Default]
    body: Annotated[str, Truncate(500)]

Command parameters and dependency injection::

    id: Annotated[int, Arg(help="Todo id")]
    assignee: Annotated[str | None, Flag(aliases=["-a"])] = None
    store: Annotated[Store, Depends(get_store)] = None
    config: Annotated[Config, Depends()] = Depends()  # resolve by type
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any


class _DefaultMarker:
    """The type of ``Default``; see ``fastaxi.Default``."""

    def __repr__(self) -> str:
        return "Default"


Default = _DefaultMarker()
"""Marks a record field as shown by default in list output.

Fields not marked are still available with ``--fields``. Without any
``Default`` marks, fastaxi picks up to four fields itself (id, title, status...).

Example:
    ```python
    class Todo(BaseModel):
        id: Annotated[int, Default]
        title: Annotated[str, Default]
        body: str = ""

    # $ todo list
    # id,title
    # 1,Ship v1
    ```
"""


@dataclass(frozen=True)
class Truncate:
    """Truncate a string field to ``chars`` characters unless ``--full`` is passed.

    The cut value ends with how much of it is shown, and the output suggests
    the same command with ``--full``.

    Example:
        ```python
        class Todo(BaseModel):
            id: int
            body: Annotated[str, Truncate(500)]

        # $ todo view 42
        # id: 42
        # body: "Cover the quickstart… (500 of 2048 chars)"
        # help[1]: todo view 42 --full
        ```
    """

    chars: int = 1000

    def __post_init__(self) -> None:
        if self.chars < 1:
            raise ValueError("Truncate(chars) must be >= 1")


@dataclass(frozen=True)
class ParamInfo:
    """Base of ``Arg`` and ``Flag``: a parameter's help text.

    Use ``Arg`` or ``Flag`` rather than this class. ``help`` overrides the
    docstring's description of the parameter.

    Example:
        ```python
        limit: Annotated[int, Flag(help="Maximum rows")] = 50

        # $ todo list --help
        #   --limit <limit>  Maximum rows (default: 50)
        ```
    """

    help: str | None = None


@dataclass(frozen=True)
class Arg(ParamInfo):
    """A positional argument.

    Parameters without a default are positional already; ``Arg`` adds help
    text, or makes a parameter that has a default an optional positional.

    Example:
        ```python
        @app.command()
        def view(id: Annotated[int, Arg(help="Todo id")]) -> Todo: ...

        @app.command()
        def search(query: Annotated[str, Arg(help="Text to look for")] = "") -> list[Todo]: ...

        # $ todo view --help        ->  usage: todo view <id> [flags]
        # $ todo search --help      ->  usage: todo search [<query>] [flags]
        ```
    """


@dataclass(frozen=True)
class Flag(ParamInfo):
    """A ``--flag``.

    Parameters with a default are flags already; ``Flag`` adds help text and
    spellings, or makes a required parameter a required flag.
    ``aliases`` are extra spellings that are accepted (e.g. ``["-a"]``).
    ``hidden`` flags work but are left out of help and tools.

    Example:
        ```python
        @app.command(name="list")
        def list_todos(
            assignee: Annotated[str | None, Flag(aliases=["-a"])] = None,
            debug: Annotated[bool, Flag(hidden=True)] = False,
        ) -> list[Todo]: ...

        # $ todo list --help
        #   --assignee, -a <assignee>
        # $ todo list -a bob --debug    # both work; --debug is not in help
        ```
    """

    aliases: Sequence[str] = field(default=())
    hidden: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "aliases", tuple(self.aliases))


@dataclass(frozen=True)
class Injection:
    """What ``Depends(...)`` returns; matched by ``isinstance`` in callers."""

    dependency: Callable[..., Any] | None = None
    use_cache: bool = True


def Depends(
    dependency: Callable[..., Any] | None = None,
    *,
    use_cache: bool = True,
) -> Any:
    """Resolve this parameter by calling ``dependency`` instead of reading argv.

    Accepts three forms::

        Annotated[Store, Depends(get_store)]   # explicit callable
        Annotated[Config, Depends()]           # resolve Config from providers
        config: Config = Depends(get_config)   # FastAPI-style default

    ``use_cache=True`` (default) runs each callable once per invocation regardless
    of how many parameters request it; set ``use_cache=False`` to force a fresh
    instance every time. For teardown on cleanup, make the dependency a generator
    that yields a single value.

    Example:
        ```python
        from typing import Annotated
        from fastaxi import AXI, Depends

        todo_axi = AXI("todo-axi")

        def get_db() -> Db:         # heavy work here
            return Db.connect()

        @todo_axi.command(name="search")
        def search(query: str, db: Annotated[Db, Depends(get_db)]) -> list[Result]:
            "Search with pre-wired database."
            return db.query(query)
        ```
    """
    return Injection(dependency=dependency, use_cache=use_cache)
