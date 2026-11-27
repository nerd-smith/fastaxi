from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, get_args, get_origin, get_type_hints

from pydantic import BaseModel, TypeAdapter

from ._typing import (
    choices,
    is_list_type,
    is_model,
    is_union,
    split_annotated,
    strip_optional,
)
from .errors import DefinitionError
from .markers import Arg, Flag, ParamInfo

_MISSING = inspect.Parameter.empty


@dataclass
class ParamSpec:
    """One command-line parameter: a positional ``arg`` or a ``--flag``.

    Fields of a pydantic-model parameter become flags, with ``owner`` naming the
    parameter they are rebuilt into.
    """

    name: str
    kind: str  # "arg" | "flag"
    annotation: Any
    default: Any = _MISSING
    info: ParamInfo = field(default_factory=ParamInfo)
    owner: str | None = (
        None  # set for flags expanded from a pydantic model parameter
    )
    owner_model: type[BaseModel] | None = None
    description: str | None = None  # from a model field description

    @property
    def required(self) -> bool:
        """True when the parameter has no default."""
        return self.default is _MISSING

    @property
    def cli_name(self) -> str:
        """The name on the command line: ``dry-run`` for ``dry_run``."""
        return self.name.replace("_", "-")

    @property
    def flag(self) -> str:
        """The flag spelling: ``--dry-run`` for ``dry_run``."""
        return f"--{self.cli_name}"

    @property
    def is_bool(self) -> bool:
        """Bool flags take no value and also accept ``--no-<name>``."""
        return strip_optional(self.annotation) is bool

    @property
    def is_list(self) -> bool:
        """List values are comma-separated and the flag can be repeated."""
        return is_list_type(self.annotation)

    @property
    def aliases(self) -> tuple[str, ...]:
        """Extra accepted spellings, from ``Flag(aliases=...)``."""
        return tuple(self.info.aliases) if isinstance(self.info, Flag) else ()

    @property
    def hidden(self) -> bool:
        """Accepted, but left out of help and tools."""
        return isinstance(self.info, Flag) and self.info.hidden

    @property
    def display(self) -> str:
        """How errors name the parameter: ``--flag`` or ``<arg>``."""
        return self.flag if self.kind == "flag" else f"<{self.cli_name}>"

    def placeholder(self) -> str:
        """A flag's value in help: ``<id>``, ``<open|done>``, ``<tag,...>``; empty for bools."""
        if self.is_bool:
            return ""
        allowed = choices(self.annotation)
        if allowed:
            return "<" + "|".join(allowed) + ">"
        if self.is_list:
            return f"<{self.cli_name},...>"
        return f"<{self.cli_name}>"

    @property
    def adapter(self) -> TypeAdapter[Any]:
        """Pydantic validator for the annotation, built on first use."""
        if not hasattr(self, "_adapter"):
            self._adapter = TypeAdapter(self.annotation)
        return self._adapter


def _clean_annotation(annotation: Any) -> tuple[Any, ParamInfo | None]:
    """Strip fastaxi markers out of ``Annotated``, keeping pydantic constraints."""
    if is_union(annotation):
        # Python 3.10's get_type_hints wraps params defaulting to None as
        # Optional[Annotated[X | None, ...]], hiding the metadata one level down.
        inner = [
            member
            for member in get_args(annotation)
            if get_origin(member) is Annotated
        ]
        if len(inner) == 1:
            return _clean_annotation(inner[0])
    base, metadata = split_annotated(annotation)
    info = next(
        (marker for marker in metadata if isinstance(marker, ParamInfo)),
        None,
    )
    constraints = tuple(
        marker for marker in metadata if not isinstance(marker, ParamInfo)
    )
    return (Annotated[(base, *constraints)] if constraints else base), info  # type: ignore[return-value]


def build_params(fn: Callable[..., Any], where: str) -> list[ParamSpec]:
    """Parameter specs from ``fn``'s signature. Raises ``DefinitionError`` for unsupported or clashing parameters."""
    try:
        type_hints = get_type_hints(fn, include_extras=True)
    except NameError as exc:
        raise DefinitionError(
            f"{where}: cannot resolve type hints ({exc})",
        ) from exc

    specs: list[ParamSpec] = []
    for param in inspect.signature(fn).parameters.values():
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            raise DefinitionError(
                f"{where}: *args/**kwargs are not supported ({param.name})",
            )
        annotation, info = _clean_annotation(type_hints.get(param.name, str))

        if info is None and is_model(strip_optional(annotation)):
            model: type[BaseModel] = strip_optional(annotation)
            for field_name, field_info in model.model_fields.items():
                field_annotation, field_marker = _clean_annotation(
                    Annotated[(field_info.annotation, *field_info.metadata)]
                    if field_info.metadata
                    else field_info.annotation,
                )
                specs.append(
                    ParamSpec(
                        name=field_name,
                        kind="flag",
                        annotation=field_annotation,
                        default=_MISSING
                        if field_info.is_required()
                        else field_info.get_default(call_default_factory=True),
                        info=field_marker or Flag(),
                        owner=param.name,
                        owner_model=model,
                        description=field_info.description,
                    ),
                )
            continue

        if isinstance(info, Arg):
            kind = "arg"
        elif isinstance(info, Flag) or strip_optional(annotation) is bool:
            kind = "flag"
        else:
            kind = "arg" if param.default is _MISSING else "flag"
        default = param.default
        if (
            kind == "flag"
            and default is _MISSING
            and strip_optional(annotation) is bool
        ):
            default = False
        specs.append(
            ParamSpec(
                name=param.name,
                kind=kind,
                annotation=annotation,
                default=default,
                info=info or ParamInfo(),
            ),
        )

    seen: dict[str, str] = {}
    for spec in specs:
        for spelling in (
            spec.flag if spec.kind == "flag" else spec.name,
            *spec.aliases,
        ):
            if spelling in seen:
                raise DefinitionError(f"{where}: {spelling} is defined twice")
            seen[spelling] = spec.name
    args = [spec for spec in specs if spec.kind == "arg"]
    for spec in args[:-1]:
        if spec.is_list:
            raise DefinitionError(
                f"{where}: only the last positional argument may be a list ({spec.name})",
            )
    return specs
