from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, TypeAlias, get_args, get_origin

from ._typing import (
    LIST_ORIGINS,
    is_scalar,
    record_fields,
    split_annotated,
    strip_optional,
)
from .errors import DefinitionError, UsageError, did_you_mean
from .markers import Default, Truncate

Format: TypeAlias = Literal["toon", "csv"]
FORMATS: tuple[str, ...] = ("toon", "csv")
MAX_DEFAULT_FIELDS = 4

_ID_NAMES = ("id", "key", "number", "uuid", "slug")
_NAME_NAMES = ("title", "name", "summary", "subject")
_STATUS_NAMES = ("status", "state")


@dataclass
class OutputPlan:
    """How a command's results are shown, decided once at registration by ``build_plan``."""

    shape: Literal["list", "object", "any"]
    record: type | None = (
        None  # the record type of the list items, or of the single object
    )
    fields: list[str] = field(default_factory=list)
    defaults: list[str] = field(default_factory=list)
    truncate: dict[str, int] = field(default_factory=dict)
    csv_ok: bool = False
    format: Format = "toon"
    items_key: str = "items"

    @property
    def is_list(self) -> bool:
        """Whether the command returns a list."""
        return self.shape == "list"

    @property
    def supports_fields(self) -> bool:
        """Whether ``--fields`` applies: the command returns a list of records."""
        return self.is_list and self.record is not None

    def resolve_fields(self, requested: str | None) -> list[str] | None:
        """Parse a ``--fields`` value into paths. ``None`` means "show everything"."""
        if not self.supports_fields:
            return None
        if requested is None:
            return list(self.defaults) or None
        if requested.strip() == "all":
            return list(self.fields)
        paths = [path.strip() for path in requested.split(",") if path.strip()]
        if not paths:
            raise UsageError(
                "--fields needs at least one field",
                fields=self.fields,
            )
        assert self.record is not None
        available = all_field_paths(self.record)
        for path in paths:
            if path not in available:
                raise UsageError(
                    f"unknown field {path}",
                    hint=did_you_mean(path, available),
                    fields=self.fields,
                )
        return paths


@functools.cache
def truncations(record: type) -> dict[str, int]:
    """``{field: max chars}`` for the record's ``Truncate`` fields."""
    out: dict[str, int] = {}
    for record_field in record_fields(record) or ():
        for marker in record_field.metadata:
            if isinstance(marker, Truncate):
                out[record_field.name] = marker.chars
    return out


@functools.cache
def all_field_paths(record: type, prefix: str = "") -> tuple[str, ...]:
    """Top-level names plus dotted paths into nested records (``author.login``)."""
    paths: list[str] = []
    for record_field in record_fields(record) or ():
        path = prefix + record_field.name
        paths.append(path)
        inner = strip_optional(record_field.annotation)
        if record_fields(inner) is not None:
            paths.extend(all_field_paths(inner, path + "."))
    return tuple(paths)


def _classify(return_type: object) -> tuple[str, Any]:
    if (
        return_type is inspect.Signature.empty
        or return_type is Any
        or return_type is None
        or return_type is type(None)
    ):
        return "any", None
    return_type, _ = split_annotated(return_type)
    if get_origin(return_type) in LIST_ORIGINS:
        args = get_args(return_type)
        return "list", args[0] if args else Any
    if record_fields(return_type) is not None:
        return "object", return_type
    return "any", None


def _infer_defaults(record: type, limit: int) -> list[str]:
    fields = record_fields(record) or ()
    scalars = [
        record_field.name
        for record_field in fields
        if is_scalar(record_field.annotation)
    ]
    required = {
        record_field.name for record_field in fields if record_field.required
    }
    picked: list[str] = []

    def take(predicate: Callable[[str], bool]) -> None:
        for field_name in scalars:
            if (
                field_name not in picked
                and predicate(field_name)
                and len(picked) < limit
            ):
                picked.append(field_name)
                return

    take(
        lambda field_name: (
            field_name in _ID_NAMES or field_name.endswith("_id")
        ),
    )
    take(lambda field_name: field_name in _NAME_NAMES)
    take(lambda field_name: field_name in _STATUS_NAMES)
    for field_name in scalars:
        if len(picked) >= limit:
            break
        if field_name not in picked and field_name in required:
            picked.append(field_name)
    if not picked:
        picked = scalars[:limit]
    # keep declaration order so columns read naturally
    order = [record_field.name for record_field in fields]
    return sorted(picked, key=order.index)


def plural(name: str) -> str:
    """The key list output appears under: ``"TodoItem"`` -> ``"todo_items"``."""
    snake = "".join(
        "_" + char.lower() if char.isupper() else char for char in name
    ).lstrip("_")
    if snake.endswith("y") and not snake.endswith(("ay", "ey", "oy", "uy")):
        return snake[:-1] + "ies"
    if snake.endswith(("s", "x", "z", "ch", "sh")):
        return snake + "es"
    return snake + "s"


def build_plan(
    return_type: Any,
    *,
    where: str,
    response_format: str | None = None,
    app_format: str | None = None,
    default_fields: list[str] | None = None,
    max_default_fields: int = MAX_DEFAULT_FIELDS,
    is_home: bool = False,
) -> OutputPlan:
    """Plan a command's output from its return annotation.

    Raises ``DefinitionError`` for options that do not fit the return type;
    ``where`` names the command in those messages.
    """
    shape, item = _classify(return_type)
    fields = record_fields(item)
    plan = OutputPlan(shape=shape, record=item if fields is not None else None)  # type: ignore[arg-type]

    if fields is not None:
        plan.fields = [record_field.name for record_field in fields]
        plan.truncate = truncations(item)

    if plan.is_list:
        # Lists of records get a plural key ("Todo" -> "todos"); anything
        # else falls back to "items".
        plan.items_key = (
            plural(item.__name__) if fields is not None else "items"
        )
        if fields is not None:
            plan.csv_ok = all(
                is_scalar(record_field.annotation) for record_field in fields
            )
            explicit = (
                list(default_fields)
                if default_fields
                else [
                    record_field.name
                    for record_field in fields
                    if any(
                        marker is Default for marker in record_field.metadata
                    )
                ]
            )
            for field_name in explicit:
                if field_name not in plan.fields:
                    raise DefinitionError(
                        f"{where}: default field {field_name!r} is not a field of {item.__name__}",
                    )
            if len(explicit) > max_default_fields:
                raise DefinitionError(
                    f"{where}: {len(explicit)} default fields ({', '.join(explicit)}); AXI lists show at most "
                    f"{max_default_fields}. Mark fewer fields Default or pass max_default_fields=...",
                )
            plan.defaults = explicit or _infer_defaults(
                item,
                max_default_fields,
            )
    elif default_fields:
        raise DefinitionError(
            f"{where}: default_fields only applies to commands that return a list",
        )

    for label, output_format in (
        ("response_format", response_format),
        ("app response_format", app_format),
    ):
        if output_format is not None and output_format not in FORMATS:
            raise DefinitionError(
                f"{where}: {label} must be one of {FORMATS}, got {output_format!r}",
            )

    if is_home:
        plan.format = "toon"
    elif response_format == "csv" and not plan.csv_ok:
        raise DefinitionError(
            f"{where}: response_format='csv' needs a list of records whose fields are all plain values",
        )
    elif response_format is not None:
        plan.format = response_format  # type: ignore[assignment]
    elif app_format is not None:
        plan.format = "csv" if app_format == "csv" and plan.csv_ok else "toon"
    else:
        plan.format = "csv" if plan.csv_ok else "toon"
    return plan
