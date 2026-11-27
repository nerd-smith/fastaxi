from __future__ import annotations

import dataclasses
import functools
import types
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from pathlib import PurePath
from typing import (
    Annotated,
    Any,
    ClassVar,
    Literal,
    TypeGuard,
    Union,
    cast,
    get_args,
    get_origin,
    get_type_hints,
)
from uuid import UUID

from pydantic import BaseModel
from pydantic_core import to_jsonable_python
from typing_extensions import is_typeddict

SCALAR_TYPES: tuple[type, ...] = (
    str,
    int,
    float,
    bool,
    Decimal,
    date,
    datetime,
    time,
    timedelta,
    UUID,
    PurePath,
)
LIST_ORIGINS = (list, tuple, set, frozenset, Sequence)


def split_annotated(annotation: Any) -> tuple[Any, tuple[Any, ...]]:
    """``Annotated[X, a, b]`` -> ``(X, (a, b))``; anything else -> ``(annotation, ())``."""
    if get_origin(annotation) is Annotated:
        base, *metadata = get_args(annotation)
        return base, tuple(metadata)
    return annotation, ()


def is_union(annotation: Any) -> bool:
    return get_origin(annotation) in (Union, types.UnionType)


def strip_optional(annotation: Any) -> Any:
    """``X | None`` -> ``X``. Other unions are returned unchanged."""
    annotation, _ = split_annotated(annotation)
    if is_union(annotation):
        args = [
            member
            for member in get_args(annotation)
            if member is not type(None)
        ]
        if len(args) == 1:
            return strip_optional(args[0])
    return annotation


def is_scalar(annotation: Any) -> bool:
    annotation, _ = split_annotated(annotation)
    if annotation is Any:
        return False
    if is_union(annotation):
        return all(
            member is type(None) or is_scalar(member)
            for member in get_args(annotation)
        )
    if get_origin(annotation) is Literal:
        return True
    return isinstance(annotation, type) and issubclass(
        annotation,
        SCALAR_TYPES + (Enum,),
    )


def is_list_type(annotation: Any) -> bool:
    annotation = strip_optional(annotation)
    return get_origin(annotation) in LIST_ORIGINS or annotation in (
        list,
        tuple,
        set,
        frozenset,
    )


def list_item_type(annotation: Any) -> Any:
    args = get_args(strip_optional(annotation))
    return args[0] if args else Any


def is_model(annotation: object) -> TypeGuard[type[BaseModel]]:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


def choices(annotation: Any) -> list[str] | None:
    """Allowed values for Enum / Literal types, as strings."""
    annotation = strip_optional(annotation)
    if get_origin(annotation) is Literal:
        return [str(value) for value in get_args(annotation)]
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return [str(member.value) for member in annotation]
    return None


# -- record types ------------------------------------------------------------


@dataclass(frozen=True)
class RecordField:
    name: str
    annotation: Any  # with Annotated metadata stripped
    metadata: tuple[Any, ...]
    required: bool


def _hints(record_type: type) -> dict[str, Any]:
    try:
        return get_type_hints(record_type, include_extras=True)
    except (NameError, TypeError):
        return cast(
            dict[str, Any],
            dict(getattr(record_type, "__annotations__", {})),
        )


def _subclass(cls: type[object], bases: type | tuple[type, ...]) -> bool:
    """``issubclass`` without type narrowing (a failed check would narrow ``cls`` to Unknown)."""
    return issubclass(cls, bases)


@functools.cache
def record_fields(annotation: object) -> tuple[RecordField, ...] | None:
    """The fields of a record type, or None when ``annotation`` is not one."""
    if not isinstance(annotation, type):
        return None
    cls: type[object] = annotation
    if _subclass(cls, SCALAR_TYPES):
        return None
    if _subclass(cls, BaseModel):
        model = cast(type[BaseModel], cls)
        return tuple(
            RecordField(
                name,
                info.annotation,
                tuple(info.metadata),
                info.is_required(),
            )
            for name, info in model.model_fields.items()
        )
    type_hints = _hints(cls)
    if dataclasses.is_dataclass(cls):
        out: list[RecordField] = []
        for dataclass_field in dataclasses.fields(cls):
            base, metadata = split_annotated(
                type_hints.get(dataclass_field.name, Any),
            )
            required = (
                dataclass_field.default is dataclasses.MISSING
                and dataclass_field.default_factory is dataclasses.MISSING
            )
            out.append(
                RecordField(dataclass_field.name, base, metadata, required),
            )
        return tuple(out)
    if is_typeddict(cls):
        required_keys = cast(
            frozenset[str],
            getattr(cls, "__required_keys__", frozenset[str]()),
        )
        return tuple(
            RecordField(
                name,
                *split_annotated(field_annotation),
                name in required_keys,
            )
            for name, field_annotation in type_hints.items()
        )
    names = cast("tuple[str, ...] | None", getattr(cls, "_fields", None))
    if names is not None and tuple in cls.__mro__:  # NamedTuple
        defaults = cast(dict[str, object], getattr(cls, "_field_defaults", {}))
        return tuple(
            RecordField(
                field_name,
                *split_annotated(type_hints.get(field_name, Any)),
                field_name not in defaults,
            )
            for field_name in names
        )
    # A plain class: its annotated, public, non-ClassVar attributes.
    fields = tuple(
        RecordField(
            name,
            *split_annotated(field_annotation),
            not hasattr(cls, name),
        )
        for name, field_annotation in type_hints.items()
        if not name.startswith("_")
        and get_origin(field_annotation) is not ClassVar
        and field_annotation is not ClassVar
    )
    return fields or None


def _public_attrs(obj: object) -> dict[str, object]:
    return {
        key: value
        for key, value in vars(obj).items()
        if not key.startswith("_")
    }


def _normalize(value: object) -> object:
    """Turn NamedTuples into dicts (pydantic would serialize them as lists)."""
    asdict = getattr(value, "_asdict", None)
    if isinstance(value, tuple) and callable(asdict):
        as_dict = cast(dict[str, object], asdict())
        return {key: _normalize(item) for key, item in as_dict.items()}
    if isinstance(value, (list, tuple)):
        return [
            _normalize(item)
            for item in cast("list[object] | tuple[object, ...]", value)
        ]
    if isinstance(value, dict):
        return {
            key: _normalize(item)
            for key, item in cast(dict[object, object], value).items()
        }
    return value


def _fallback(obj: object) -> object:
    if hasattr(obj, "__dict__"):
        return _normalize(_public_attrs(obj))
    return str(obj)


def to_jsonable(value: object) -> object:
    """Plain JSON data for any supported value (models, dataclasses, dates, enums, plain objects...)."""
    return to_jsonable_python(_normalize(value), fallback=_fallback)
