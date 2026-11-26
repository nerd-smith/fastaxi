"""Record types: anything with named fields that a command can return.

Supported: pydantic models, dataclasses, TypedDicts, NamedTuples, and plain
classes with annotated attributes. ``record_fields`` gives their fields (with
``Annotated`` metadata such as ``Default`` and ``Truncate``); ``to_json``
converts instances to plain JSON data.
"""

from __future__ import annotations

import dataclasses
import functools
from dataclasses import dataclass
from typing import Any, ClassVar, cast, get_origin, get_type_hints

from pydantic import BaseModel
from pydantic_core import to_jsonable_python
from typing_extensions import is_typeddict

from ._types import SCALAR_TYPES, split_annotated


@dataclass(frozen=True)
class RecordField:
    name: str
    annotation: Any  # with Annotated metadata stripped
    metadata: tuple[Any, ...]
    required: bool


def _hints(tp: type) -> dict[str, Any]:
    try:
        return get_type_hints(tp, include_extras=True)
    except (NameError, TypeError):
        return cast(dict[str, Any], dict(getattr(tp, "__annotations__", {})))


def _subclass(cls: type[object], bases: type | tuple[type, ...]) -> bool:
    """``issubclass`` without type narrowing (a failed check would narrow ``cls`` to Unknown)."""
    return issubclass(cls, bases)


@functools.cache
def record_fields(tp: object) -> tuple[RecordField, ...] | None:
    """The fields of a record type, or None when ``tp`` is not one."""
    if not isinstance(tp, type):
        return None
    cls: type[object] = tp
    if _subclass(cls, SCALAR_TYPES):
        return None
    if _subclass(cls, BaseModel):
        model = cast(type[BaseModel], cls)
        return tuple(
            RecordField(name, info.annotation, tuple(info.metadata), info.is_required())
            for name, info in model.model_fields.items()
        )
    hints = _hints(cls)
    if dataclasses.is_dataclass(cls):
        out: list[RecordField] = []
        for f in dataclasses.fields(cls):
            base, meta = split_annotated(hints.get(f.name, Any))
            required = f.default is dataclasses.MISSING and f.default_factory is dataclasses.MISSING
            out.append(RecordField(f.name, base, meta, required))
        return tuple(out)
    if is_typeddict(cls):
        required_keys = cast(frozenset[str], getattr(cls, "__required_keys__", frozenset[str]()))
        return tuple(
            RecordField(name, *split_annotated(ann), name in required_keys) for name, ann in hints.items()
        )
    names = cast("tuple[str, ...] | None", getattr(cls, "_fields", None))
    if names is not None and tuple in cls.__mro__:  # NamedTuple
        defaults = cast(dict[str, object], getattr(cls, "_field_defaults", {}))
        return tuple(RecordField(n, *split_annotated(hints.get(n, Any)), n not in defaults) for n in names)
    # A plain class: its annotated, public, non-ClassVar attributes.
    fields = tuple(
        RecordField(name, *split_annotated(ann), not hasattr(cls, name))
        for name, ann in hints.items()
        if not name.startswith("_") and get_origin(ann) is not ClassVar and ann is not ClassVar
    )
    return fields or None


def _public_attrs(obj: object) -> dict[str, object]:
    return {k: v for k, v in vars(obj).items() if not k.startswith("_")}


def _normalize(value: object) -> object:
    """Turn NamedTuples into dicts (pydantic would serialize them as lists)."""
    asdict = getattr(value, "_asdict", None)
    if isinstance(value, tuple) and callable(asdict):
        as_dict = cast(dict[str, object], asdict())
        return {k: _normalize(v) for k, v in as_dict.items()}
    if isinstance(value, (list, tuple)):
        return [_normalize(v) for v in cast("list[object] | tuple[object, ...]", value)]
    if isinstance(value, dict):
        return {k: _normalize(v) for k, v in cast(dict[object, object], value).items()}
    return value


def _fallback(obj: object) -> object:
    if hasattr(obj, "__dict__"):
        return _normalize(_public_attrs(obj))
    return str(obj)


def to_jsonable(value: object) -> object:
    """Plain JSON data for any supported value (models, dataclasses, dates, enums, plain objects...)."""
    return to_jsonable_python(_normalize(value), fallback=_fallback)
