"""Turn a command's return value into stdout (and, for CSV, stderr) text.

Command results are converted to JSON-shaped data once, at the boundary
(``to_json``); everything after that works on the ``JSON`` type.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypeAlias, Union, cast

import toon_format

from ._records import record_fields, to_jsonable
from .response import Extras
from .schema import OutputPlan, plural, truncations

JSON: TypeAlias = Union[str, int, float, bool, None, "list[JSON]", "dict[str, JSON]"]
JSONObject: TypeAlias = "dict[str, JSON]"

ELLIPSIS = "…"


@dataclass
class Rendered:
    stdout: str
    stderr: str = ""


def to_json(value: object) -> JSON:
    """Convert records, dates, enums, etc. into plain JSON data."""
    return cast(JSON, to_jsonable(value))


def encode(data: object) -> str:
    return toon_format.encode(to_json(data))


def _get_path(data: JSON, path: str) -> JSON:
    for part in path.split("."):
        if not isinstance(data, dict):
            return None
        data = data.get(part)
    return data


def project(row: JSONObject, paths: Sequence[str]) -> JSONObject:
    """Keep only ``paths`` (dotted paths reach into nested objects)."""
    out: JSONObject = {}
    for path in paths:
        *parents, leaf = path.split(".")
        target = out
        for part in parents:
            child = target.setdefault(part, {})
            assert isinstance(child, dict)
            target = child
        target[leaf] = _get_path(row, path)
    return out


def _truncate(value: JSON, limit: int) -> tuple[JSON, int | None]:
    """Return ``(value, original_length)``; length is None when nothing was cut."""
    if isinstance(value, str) and len(value) > limit:
        return value[:limit].rstrip() + ELLIPSIS, len(value)
    return value, None


def _csv(rows: list[JSON], columns: list[str]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        cells = [row.get(c) for c in columns] if isinstance(row, dict) else [row]
        writer.writerow([_csv_cell(v) for v in cells])
    return buf.getvalue()


def _csv_cell(value: JSON) -> str | int | float:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return toon_format.encode(value)  # unreachable for CSV-eligible records; keep it readable anyway
    return value


def _with_extras(data: JSONObject, extras: Extras, more_help: list[str], *, empty: bool = False) -> JSONObject:
    """Add summary keys and suggestions (after any ``help`` the value already had)."""
    data.update(cast(JSONObject, to_json(extras.summary)))
    existing = data.pop("help", None)
    help_lines: list[JSON] = list(existing) if isinstance(existing, list) else []
    help_lines += [*extras.steps(empty=empty), *more_help]
    if help_lines:
        data["help"] = help_lines
    return data


def render(
    result: object,
    plan: OutputPlan,
    extras: Extras,
    *,
    fmt: str,
    fields: list[str] | None,
    full: bool,
    full_command: str,
) -> Rendered:
    if isinstance(result, str):
        return Rendered(result)
    if isinstance(result, (list, tuple)):
        items = list(cast("Sequence[object]", result))
        if not plan.is_list:  # unannotated command: show every field
            first = type(items[0]) if items else None
            record = first if first is not None and record_fields(first) is not None else None
            plan = OutputPlan(shape="list", record=record, items_key=plural(record.__name__) if record else "items")
            fmt, fields = "toon", None
        return _render_list(items, plan, extras, fmt=fmt, fields=fields, full=full, full_command=full_command)
    if result is None:
        return Rendered(encode(_with_extras({"result": "ok"}, extras, [])))
    data = to_json(result)
    if not isinstance(data, dict):
        return Rendered(encode(data))
    limits = {} if full else truncations(type(result))
    out: JSONObject = {}
    cut = False
    for key, value in data.items():
        if key in limits:
            value, length = _truncate(value, limits[key])
            out[key] = value
            if length is not None:
                out[f"{key}_truncated"] = f"{limits[key]} of {length} chars"
                cut = True
        else:
            out[key] = value
    return Rendered(encode(_with_extras(out, extras, [full_command] if cut else [])))


def _render_list(
    items: list[object],
    plan: OutputPlan,
    extras: Extras,
    *,
    fmt: str,
    fields: list[str] | None,
    full: bool,
    full_command: str,
) -> Rendered:
    if not items:
        msg = extras.empty or f"no {plan.items_key} found"
        return Rendered(encode(_with_extras({"result": msg}, extras, [], empty=True)))

    rows = [to_json(item) for item in items]
    record = plan.record or type(items[0])
    limits = {} if full else truncations(record)
    if fields is not None:  # only what is shown can be "cut"
        shown = {f.split(".")[0] for f in fields}
        limits = {k: v for k, v in limits.items() if k in shown}
    cut = False
    for row in rows:
        if isinstance(row, dict):
            for key, limit in limits.items():
                if key in row:
                    row[key], length = _truncate(row[key], limit)
                    cut = cut or length is not None
    if fields is not None:
        rows = [project(r, fields) if isinstance(r, dict) else r for r in rows]

    count = len(rows)
    total = extras.total if extras.total is not None else count
    meta = _with_extras({"count": f"{count} of {total} total"}, extras, [full_command] if cut else [])

    if fmt == "csv":
        columns = fields or (list(rows[0]) if isinstance(rows[0], dict) else ["value"])
        return Rendered(_csv(rows, columns), encode(meta))

    help_lines = meta.pop("help", None)
    data: JSONObject = {**meta, plan.items_key: rows}
    if help_lines is not None:
        data["help"] = help_lines
    return Rendered(encode(data))
