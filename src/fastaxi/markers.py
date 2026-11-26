"""Metadata markers used inside ``typing.Annotated``.

Model fields::

    id: Annotated[int, Default]
    body: Annotated[str, Truncate(500)]

Command parameters::

    id: Annotated[int, Arg(help="Todo id")]
    assignee: Annotated[str | None, Flag(metavar="login", aliases=["-a"])] = None
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field


class _DefaultMarker:
    """Marks a model field as shown by default in list output."""

    def __repr__(self) -> str:
        return "Default"


Default = _DefaultMarker()


@dataclass(frozen=True)
class Truncate:
    """Truncate a string field to ``chars`` characters unless ``--full`` is passed."""

    chars: int = 1000

    def __post_init__(self) -> None:
        if self.chars < 1:
            raise ValueError("Truncate(chars) must be >= 1")


@dataclass(frozen=True)
class ParamInfo:
    help: str | None = None
    metavar: str | None = None


@dataclass(frozen=True)
class Arg(ParamInfo):
    """A positional argument."""


@dataclass(frozen=True)
class Flag(ParamInfo):
    """A ``--flag``.

    ``aliases`` are extra spellings that are accepted (e.g. ``["-a"]``).
    ``old_names`` are former spellings that are rejected with a "renamed" hint.
    """

    aliases: Sequence[str] = field(default=())
    old_names: Sequence[str] = field(default=())
    hidden: bool = False

    def __post_init__(self) -> None:
        object.__setattr__(self, "aliases", tuple(self.aliases))
        object.__setattr__(self, "old_names", tuple(self.old_names))
