from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal, TypeAlias, cast

from pydantic import ValidationError
from pydantic_core import ErrorDetails

from ._typing import choices
from .errors import UsageError, did_you_mean
from .params import ParamSpec

Style: TypeAlias = Literal["cli", "tool"]
_NUMBER = re.compile(r"^-\d+(\.\d+)?$")


DEFAULT_PAGE_SIZE = 50


@dataclass
class Controls:
    """Built-in per-command flags handled by the framework."""

    help: bool = False
    fields: str | None = None
    format: str | None = None
    full: bool = False
    limit: int | None = None
    offset: int | None = None


@dataclass
class ControlSet:
    """Which built-in output flags a command accepts."""

    fields: bool = False
    format: bool = False
    full: bool = False
    paginate: bool = False

    def flags(self) -> list[str]:
        """The enabled control flags, e.g. ``["--fields", "--full"]``."""
        return [
            flag
            for flag, enabled in (
                ("--fields", self.fields),
                ("--format", self.format),
                ("--full", self.full),
                ("--limit", self.paginate),
                ("--offset", self.paginate),
            )
            if enabled
        ]


def _take_value(
    tokens: list[str],
    index: int,
    name: str,
    has_eq: str,
    value: str,
    usage: str,
) -> tuple[str, int]:
    """Value for flag ``name``: inline (``--x=v``) or the next token. Returns ``(value, next_index)``."""
    if has_eq:
        return value, index
    if index >= len(tokens):
        raise UsageError(
            f"flag {name} requires a value",
            hint=f"usage: {usage}",
        )
    return tokens[index], index + 1


def _first_error(exc: ValidationError) -> ErrorDetails:
    return exc.errors(include_url=False)[0]


def _page_number(name: str, value: str) -> int:
    """A ``--limit``/``--offset`` value: a non-negative integer."""
    if not value.isdigit():
        raise UsageError(
            f"invalid value for {name}",
            hint=f"expected a non-negative integer (got {value})",
        )
    return int(value)


def _label(spec: ParamSpec, style: Style) -> str:
    return spec.display if style == "cli" else spec.name


def _invalid(
    spec: ParamSpec,
    raw: object,
    error: ErrorDetails,
    style: Style,
) -> UsageError:
    shown = (
        ",".join(map(str, cast("list[object]", raw)))
        if isinstance(raw, list)
        else raw
    )
    allowed = choices(spec.annotation)
    hint = (
        f"expected one of {', '.join(allowed)} (got {shown})"
        if allowed
        else f"{error['msg']} (got {shown})"
    )
    return UsageError(f"invalid value for {_label(spec, style)}", hint=hint)


def parse_argv(
    tokens: list[str],
    specs: list[ParamSpec],
    allowed_controls: ControlSet,
    usage: str,
) -> tuple[dict[str, Any], Controls]:
    """Parse a command's arguments.

    Returns the converted keyword arguments and the control flags. Raises
    ``UsageError`` for bad input. With ``--help``, arguments are not validated.
    """
    flag_map: dict[str, ParamSpec] = {}
    for spec in specs:
        if spec.kind == "flag":
            flag_map[spec.flag] = spec
            for alias in spec.aliases:
                flag_map[alias] = spec
    visible = [
        spec.flag for spec in specs if spec.kind == "flag" and not spec.hidden
    ] + allowed_controls.flags()

    controls = Controls()
    raw: dict[str, Any] = {}
    positionals: list[str] = []
    index = 0
    only_positional = False
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if (
            only_positional
            or not token.startswith("-")
            or token == "-"
            or _NUMBER.match(token)
        ):
            positionals.append(token)
            continue
        if token == "--":
            only_positional = True
            continue
        name, has_eq, value = token.partition("=")

        if name in ("--help", "-h"):
            controls.help = True
            continue
        if name == "--fields" and allowed_controls.fields:
            controls.fields, index = _take_value(
                tokens,
                index,
                name,
                has_eq,
                value,
                usage,
            )
            continue
        if name == "--format" and allowed_controls.format:
            controls.format, index = _take_value(
                tokens,
                index,
                name,
                has_eq,
                value,
                usage,
            )
            continue
        if name == "--full" and allowed_controls.full:
            controls.full = True
            continue
        if name == "--limit" and allowed_controls.paginate:
            raw_limit, index = _take_value(
                tokens,
                index,
                name,
                has_eq,
                value,
                usage,
            )
            controls.limit = _page_number(name, raw_limit)
            continue
        if name == "--offset" and allowed_controls.paginate:
            raw_offset, index = _take_value(
                tokens,
                index,
                name,
                has_eq,
                value,
                usage,
            )
            controls.offset = _page_number(name, raw_offset)
            continue

        spec = flag_map.get(name)
        negate = False
        if spec is None and name.startswith("--no-"):
            candidate = flag_map.get("--" + name[5:])
            if candidate is not None and candidate.is_bool:
                spec, negate = candidate, True
        if spec is None:
            raise UsageError(
                f"unknown flag {name}",
                hint=did_you_mean(name, visible),
                flags=visible,
            )

        if spec.is_bool:
            raw[spec.name] = value if has_eq else (not negate)
        elif spec.is_list:
            joined, index = _take_value(
                tokens,
                index,
                name,
                has_eq,
                value,
                usage,
            )
            raw.setdefault(spec.name, []).extend(
                value for value in joined.split(",") if value
            )
        else:
            raw[spec.name], index = _take_value(
                tokens,
                index,
                name,
                has_eq,
                value,
                usage,
            )

    arg_specs = [spec for spec in specs if spec.kind == "arg"]
    for spec in arg_specs:
        if not positionals:
            break
        if spec.is_list:
            raw[spec.name] = positionals
            positionals = []
        else:
            raw[spec.name] = positionals.pop(0)
    if controls.help:
        return {}, controls
    if positionals:
        raise UsageError(
            f"unexpected argument {positionals[0]}",
            hint=f"usage: {usage}",
        )
    return convert(specs, raw, usage=usage), controls


def convert(
    specs: list[ParamSpec],
    raw: dict[str, Any],
    *,
    usage: str = "",
    style: Style = "cli",
) -> dict[str, Any]:
    """Validate raw values (strings from argv, or Python values from a tool call).

    Returns the keyword arguments for the command function, with pydantic-model
    parameters rebuilt from their fields. ``style`` picks how errors name
    parameters: ``--flag`` for the CLI, ``name`` for tool calls.
    """
    hint = f"usage: {usage}" if usage else None
    values: dict[str, Any] = {}
    models: dict[str, dict[str, Any]] = {}
    for spec in specs:
        if spec.owner is not None:
            if spec.name in raw:
                models.setdefault(spec.owner, {})[spec.name] = raw[spec.name]
            continue
        if spec.name not in raw:
            if spec.required:
                noun = (
                    "argument"
                    if spec.kind == "arg" or style == "tool"
                    else "flag"
                )
                raise UsageError(
                    f"missing required {noun} {_label(spec, style)}",
                    hint=hint,
                )
            values[spec.name] = spec.default
            continue
        try:
            values[spec.name] = spec.adapter.validate_python(raw[spec.name])
        except ValidationError as exc:
            raise _invalid(
                spec,
                raw[spec.name],
                _first_error(exc),
                style,
            ) from None

    for owner, model in {
        spec.owner: spec.owner_model for spec in specs if spec.owner
    }.items():
        assert model is not None
        data = models.get(owner, {})
        try:
            values[owner] = model.model_validate(data)
        except ValidationError as exc:
            error = _first_error(exc)
            field_name = str(error["loc"][0]) if error["loc"] else ""
            spec = next(
                (
                    spec
                    for spec in specs
                    if spec.owner == owner and spec.name == field_name
                ),
                None,
            )
            if spec is None:
                raise UsageError(f"invalid input: {error['msg']}") from None
            if error["type"] == "missing":
                noun = "flag" if style == "cli" else "argument"
                raise UsageError(
                    f"missing required {noun} {_label(spec, style)}",
                    hint=hint,
                ) from None
            raise _invalid(spec, data.get(field_name), error, style) from None
    return values
