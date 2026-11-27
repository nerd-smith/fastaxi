from __future__ import annotations

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TypeAlias, Union, cast

import toon_format

from ._typing import record_fields, to_jsonable
from .output import OutputPlan, plural, truncations
from .response import Extras

JSON: TypeAlias = Union[
    str,
    int,
    float,
    bool,
    None,
    "list[JSON]",
    "dict[str, JSON]",
]
JSONObject: TypeAlias = "dict[str, JSON]"

ELLIPSIS = "…"


@dataclass
class Rendered:
    """Text to write: ``stdout``, and for CSV output the metadata that goes to ``stderr``."""

    stdout: str
    stderr: str = ""


def to_json(value: object) -> JSON:
    """Convert records, dates, enums, etc. into plain JSON data."""
    return cast(JSON, to_jsonable(value))


def encode(data: object) -> str:
    """``data`` as TOON text."""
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
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(columns)
    for row in rows:
        cells = (
            [row.get(column) for column in columns]
            if isinstance(row, dict)
            else [row]
        )
        writer.writerow([_csv_cell(value) for value in cells])
    return buffer.getvalue()


def _csv_cell(value: JSON) -> str | int | float:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, dict)):
        return toon_format.encode(
            value,
        )  # unreachable for CSV-eligible records; keep it readable anyway
    return value


def _with_extras(
    data: JSONObject,
    extras: Extras,
    more_help: list[str],
    *,
    empty: bool = False,
) -> JSONObject:
    """Add summary keys and suggestions (after any ``help`` the value already had)."""
    data.update(cast(JSONObject, to_json(extras.summary)))
    existing = data.pop("help", None)
    help_lines: list[JSON] = (
        list(existing) if isinstance(existing, list) else []
    )
    help_lines += [*extras.steps(empty=empty), *more_help]
    if help_lines:
        data["help"] = help_lines
    return data


def render(
    result: object,
    plan: OutputPlan,
    extras: Extras,
    *,
    output_format: str,
    fields: list[str] | None,
    full: bool,
    full_command: str,
) -> Rendered:
    """Turn a command's result into output text.

    ``fields`` is the resolved ``--fields`` selection (None shows everything),
    ``full`` turns off truncation, and ``full_command`` is suggested when
    something was truncated.
    """
    if isinstance(result, str):
        return Rendered(result)
    if isinstance(result, (list, tuple)):
        items = list(cast("Sequence[object]", result))
        if not plan.is_list:  # unannotated command: show every field
            first = type(items[0]) if items else None
            record = (
                first
                if first is not None and record_fields(first) is not None
                else None
            )
            plan = OutputPlan(
                shape="list",
                record=record,
                items_key=plural(record.__name__) if record else "items",
            )
            output_format, fields = "toon", None
        return _render_list(
            items,
            plan,
            extras,
            output_format=output_format,
            fields=fields,
            full=full,
            full_command=full_command,
        )
    if result is None:
        return Rendered(encode(_with_extras({"result": "ok"}, extras, [])))
    data = to_json(result)
    if not isinstance(data, dict):
        return Rendered(encode(data))
    limits = {} if full else truncations(type(result))
    out: JSONObject = {}
    truncated = False
    for key, value in data.items():
        if key in limits:
            value, length = _truncate(value, limits[key])
            if length is not None:
                # say how much was cut right where it was cut
                value = f"{value} ({limits[key]} of {length} chars)"
                truncated = True
        out[key] = value
    return Rendered(
        encode(_with_extras(out, extras, [full_command] if truncated else [])),
    )


def _render_list(
    items: list[object],
    plan: OutputPlan,
    extras: Extras,
    *,
    output_format: str,
    fields: list[str] | None,
    full: bool,
    full_command: str,
) -> Rendered:
    if not items:
        message = extras.empty or f"no {plan.items_key} found"
        return Rendered(
            encode(_with_extras({"result": message}, extras, [], empty=True)),
        )

    rows = [to_json(item) for item in items]
    record = plan.record or type(items[0])
    limits = {} if full else truncations(record)
    if fields is not None:  # only what is shown can be "cut"
        shown = {field_path.split(".")[0] for field_path in fields}
        limits = {
            field_name: limit
            for field_name, limit in limits.items()
            if field_name in shown
        }
    truncated = False
    for row in rows:
        if isinstance(row, dict):
            for key, limit in limits.items():
                if key in row:
                    row[key], length = _truncate(row[key], limit)
                    truncated = truncated or length is not None
    if fields is not None:
        rows = [
            project(row, fields) if isinstance(row, dict) else row
            for row in rows
        ]

    count = len(rows)
    total = extras.total if extras.total is not None else count
    metadata = _with_extras(
        {"count": f"{count} of {total} total"},
        extras,
        [full_command] if truncated else [],
    )

    if output_format == "csv":
        columns = fields or (
            list(rows[0]) if isinstance(rows[0], dict) else ["value"]
        )
        return Rendered(_csv(rows, columns), encode(metadata))

    help_lines = metadata.pop("help", None)
    data: JSONObject = {**metadata, plan.items_key: rows}
    if help_lines is not None:
        data["help"] = help_lines
    return Rendered(encode(data))
