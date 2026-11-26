"""Turn a command's return annotation into an output plan.

The plan decides: list vs detail shape, default fields, which fields ``--fields``
accepts, which fields are truncated, and whether output is TOON or CSV.
"""

from __future__ import annotations

import difflib
import functools
import inspect
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, get_args, get_origin

from ._records import record_fields
from ._types import LIST_ORIGINS, is_scalar, split_annotated, strip_optional
from .errors import DefinitionError, UsageError
from .markers import Default, Truncate

Format = Literal["toon", "csv"]
FORMATS: tuple[str, ...] = ("toon", "csv")
MAX_DEFAULT_FIELDS = 4

_ID_NAMES = ("id", "key", "number", "uuid", "slug")
_NAME_NAMES = ("title", "name", "summary", "subject")
_STATUS_NAMES = ("status", "state")


@dataclass
class OutputPlan:
    shape: Literal["list", "object", "any"]
    record: type | None = None  # the record type of the list items, or of the single object
    fields: list[str] = field(default_factory=list)
    defaults: list[str] = field(default_factory=list)
    truncate: dict[str, int] = field(default_factory=dict)
    csv_ok: bool = False
    format: Format = "toon"
    items_key: str = "items"

    @property
    def is_list(self) -> bool:
        return self.shape == "list"

    @property
    def supports_fields(self) -> bool:
        return self.is_list and self.record is not None

    def resolve_fields(self, raw: str | None) -> list[str] | None:
        """Parse a ``--fields`` value into paths. ``None`` means "show everything"."""
        if not self.supports_fields:
            return None
        if raw is None:
            return list(self.defaults) or None
        if raw.strip() == "all":
            return list(self.fields)
        paths = [p.strip() for p in raw.split(",") if p.strip()]
        if not paths:
            raise UsageError("--fields needs at least one field", fields=self.fields)
        assert self.record is not None
        available = all_field_paths(self.record)
        for p in paths:
            if p not in available:
                close = difflib.get_close_matches(p, available, n=1)
                raise UsageError(
                    f"unknown field {p}",
                    hint=f"did you mean {close[0]}?" if close else None,
                    fields=self.fields,
                )
        return paths


@functools.cache
def truncations(record: type) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in record_fields(record) or ():
        for meta in f.metadata:
            if isinstance(meta, Truncate):
                out[f.name] = meta.chars
    return out


@functools.cache
def all_field_paths(record: type, prefix: str = "") -> tuple[str, ...]:
    """Top-level names plus dotted paths into nested records (``author.login``)."""
    paths: list[str] = []
    for f in record_fields(record) or ():
        path = prefix + f.name
        paths.append(path)
        inner = strip_optional(f.annotation)
        if record_fields(inner) is not None:
            paths.extend(all_field_paths(inner, path + "."))
    return tuple(paths)


def _classify(rt: object) -> tuple[str, Any]:
    if rt is inspect.Signature.empty or rt is Any or rt is None or rt is type(None):
        return "any", None
    rt, _ = split_annotated(rt)
    if get_origin(rt) in LIST_ORIGINS:
        args = get_args(rt)
        return "list", args[0] if args else Any
    if record_fields(rt) is not None:
        return "object", rt
    return "any", None


def _infer_defaults(record: type, limit: int) -> list[str]:
    fields = record_fields(record) or ()
    scalars = [f.name for f in fields if is_scalar(f.annotation)]
    required = {f.name for f in fields if f.required}
    picked: list[str] = []

    def take(pred: Callable[[str], bool]) -> None:
        for n in scalars:
            if n not in picked and pred(n) and len(picked) < limit:
                picked.append(n)
                return

    take(lambda n: n in _ID_NAMES or n.endswith("_id"))
    take(lambda n: n in _NAME_NAMES)
    take(lambda n: n in _STATUS_NAMES)
    for n in scalars:
        if len(picked) >= limit:
            break
        if n not in picked and n in required:
            picked.append(n)
    if not picked:
        picked = scalars[:limit]
    # keep declaration order so columns read naturally
    order = [f.name for f in fields]
    return sorted(picked, key=order.index)


def plural(name: str) -> str:
    snake = "".join("_" + c.lower() if c.isupper() else c for c in name).lstrip("_")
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
    items_key: str | None = None,
    is_home: bool = False,
) -> OutputPlan:
    shape, item = _classify(return_type)
    fields = record_fields(item)
    plan = OutputPlan(shape=shape, record=item if fields is not None else None)  # type: ignore[arg-type]

    if fields is not None:
        plan.fields = [f.name for f in fields]
        plan.truncate = truncations(item)

    if plan.is_list:
        plan.items_key = items_key or (plural(item.__name__) if fields is not None else "items")
        if fields is not None:
            plan.csv_ok = all(is_scalar(f.annotation) for f in fields)
            explicit = list(default_fields) if default_fields else [
                f.name for f in fields if any(m is Default for m in f.metadata)
            ]
            for n in explicit:
                if n not in plan.fields:
                    raise DefinitionError(f"{where}: default field {n!r} is not a field of {item.__name__}")
            if len(explicit) > max_default_fields:
                raise DefinitionError(
                    f"{where}: {len(explicit)} default fields ({', '.join(explicit)}); AXI lists show at most "
                    f"{max_default_fields}. Mark fewer fields Default or pass max_default_fields=..."
                )
            plan.defaults = explicit or _infer_defaults(item, max_default_fields)
    elif default_fields:
        raise DefinitionError(f"{where}: default_fields only applies to commands that return a list")

    for label, fmt in (("response_format", response_format), ("app response_format", app_format)):
        if fmt is not None and fmt not in FORMATS:
            raise DefinitionError(f"{where}: {label} must be one of {FORMATS}, got {fmt!r}")

    if is_home:
        plan.format = "toon"
    elif response_format == "csv" and not plan.csv_ok:
        raise DefinitionError(
            f"{where}: response_format='csv' needs a list of records whose fields are all plain values"
        )
    elif response_format is not None:
        plan.format = response_format  # type: ignore[assignment]
    elif app_format is not None:
        plan.format = "csv" if app_format == "csv" and plan.csv_ok else "toon"
    else:
        plan.format = "csv" if plan.csv_ok else "toon"
    return plan
