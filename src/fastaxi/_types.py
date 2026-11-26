"""Small typing helpers shared by schema and params."""

from __future__ import annotations

import types
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
from pathlib import PurePath
from typing import Annotated, Any, Literal, TypeGuard, Union, get_args, get_origin
from uuid import UUID

from pydantic import BaseModel

SCALAR_TYPES: tuple[type, ...] = (
    str, int, float, bool, Decimal, date, datetime, time, timedelta, UUID, PurePath,
)
LIST_ORIGINS = (list, tuple, set, frozenset, Sequence)


def split_annotated(tp: Any) -> tuple[Any, tuple[Any, ...]]:
    """``Annotated[X, a, b]`` -> ``(X, (a, b))``; anything else -> ``(tp, ())``."""
    if get_origin(tp) is Annotated:
        base, *meta = get_args(tp)
        return base, tuple(meta)
    return tp, ()


def is_union(tp: Any) -> bool:
    return get_origin(tp) in (Union, types.UnionType)


def strip_optional(tp: Any) -> Any:
    """``X | None`` -> ``X``. Other unions are returned unchanged."""
    tp, _ = split_annotated(tp)
    if is_union(tp):
        args = [a for a in get_args(tp) if a is not type(None)]
        if len(args) == 1:
            return strip_optional(args[0])
    return tp


def is_scalar(tp: Any) -> bool:
    tp, _ = split_annotated(tp)
    if tp is Any:
        return False
    if is_union(tp):
        return all(a is type(None) or is_scalar(a) for a in get_args(tp))
    if get_origin(tp) is Literal:
        return True
    return isinstance(tp, type) and issubclass(tp, SCALAR_TYPES + (Enum,))


def is_list_type(tp: Any) -> bool:
    tp = strip_optional(tp)
    return get_origin(tp) in LIST_ORIGINS or tp in (list, tuple, set, frozenset)


def list_item_type(tp: Any) -> Any:
    args = get_args(strip_optional(tp))
    return args[0] if args else Any


def is_model(tp: object) -> TypeGuard[type[BaseModel]]:
    return isinstance(tp, type) and issubclass(tp, BaseModel)


def choices(tp: Any) -> list[str] | None:
    """Allowed values for Enum / Literal types, as strings."""
    tp = strip_optional(tp)
    if get_origin(tp) is Literal:
        return [str(a) for a in get_args(tp)]
    if isinstance(tp, type) and issubclass(tp, Enum):
        return [str(m.value) for m in tp]
    return None
