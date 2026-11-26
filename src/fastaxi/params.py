"""Build parameter specs from a function signature, and parse argv against them.

Values are converted and validated with pydantic. Every failure is a
``UsageError`` (exit 2) that names the flag and lists what is valid.
"""

from __future__ import annotations

import difflib
import inspect
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Literal, cast, get_args, get_origin, get_type_hints

from pydantic import BaseModel, TypeAdapter, ValidationError
from pydantic_core import ErrorDetails

from ._types import choices, is_list_type, is_model, is_union, split_annotated, strip_optional
from .errors import DefinitionError, UsageError
from .markers import Arg, Flag, ParamInfo

_MISSING = inspect.Parameter.empty
Style = Literal["cli", "tool"]
_NUMBER = re.compile(r"^-\d+(\.\d+)?$")


@dataclass
class ParamSpec:
    name: str
    kind: str  # "arg" | "flag"
    annotation: Any
    default: Any = _MISSING
    info: ParamInfo = field(default_factory=ParamInfo)
    owner: str | None = None  # set for flags expanded from a pydantic model parameter
    owner_model: type[BaseModel] | None = None
    description: str | None = None  # from a model field description

    @property
    def required(self) -> bool:
        return self.default is _MISSING

    @property
    def flag(self) -> str:
        return "--" + self.name.replace("_", "-")

    @property
    def is_bool(self) -> bool:
        return strip_optional(self.annotation) is bool

    @property
    def is_list(self) -> bool:
        return is_list_type(self.annotation)

    @property
    def aliases(self) -> tuple[str, ...]:
        return tuple(self.info.aliases) if isinstance(self.info, Flag) else ()

    @property
    def old_names(self) -> tuple[str, ...]:
        return tuple(self.info.old_names) if isinstance(self.info, Flag) else ()

    @property
    def hidden(self) -> bool:
        return isinstance(self.info, Flag) and self.info.hidden

    @property
    def display(self) -> str:
        return self.flag if self.kind == "flag" else f"<{self.name}>"

    def metavar(self) -> str:
        if self.is_bool:
            return ""
        opts = choices(self.annotation)
        if opts:
            return "<" + "|".join(opts) + ">"
        name = self.info.metavar or self.name.replace("_", "-")
        return f"<{name},...>" if self.is_list else f"<{name}>"

    @property
    def adapter(self) -> TypeAdapter[Any]:
        if not hasattr(self, "_adapter"):
            self._adapter = TypeAdapter(self.annotation)
        return self._adapter


def _clean_annotation(tp: Any) -> tuple[Any, ParamInfo | None]:
    """Strip fastaxi markers out of ``Annotated``, keeping pydantic constraints."""
    if is_union(tp):
        # Python 3.10's get_type_hints wraps params defaulting to None as
        # Optional[Annotated[X | None, ...]], hiding the metadata one level down.
        inner = [a for a in get_args(tp) if get_origin(a) is Annotated]
        if len(inner) == 1:
            return _clean_annotation(inner[0])
    base, meta = split_annotated(tp)
    info = next((m for m in meta if isinstance(m, ParamInfo)), None)
    rest = tuple(m for m in meta if not isinstance(m, ParamInfo))
    return (Annotated[(base, *rest)] if rest else base), info  # type: ignore[return-value]


def build_params(fn: Callable[..., Any], where: str) -> list[ParamSpec]:
    try:
        hints = get_type_hints(fn, include_extras=True)
    except NameError as exc:
        raise DefinitionError(f"{where}: cannot resolve type hints ({exc})") from exc

    specs: list[ParamSpec] = []
    for p in inspect.signature(fn).parameters.values():
        if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
            raise DefinitionError(f"{where}: *args/**kwargs are not supported ({p.name})")
        annotation, info = _clean_annotation(hints.get(p.name, str))

        if info is None and is_model(strip_optional(annotation)):
            model: type[BaseModel] = strip_optional(annotation)
            for fname, finfo in model.model_fields.items():
                fann, finfo_marker = _clean_annotation(
                    Annotated[(finfo.annotation, *finfo.metadata)] if finfo.metadata else finfo.annotation
                )
                specs.append(ParamSpec(
                    name=fname,
                    kind="flag",
                    annotation=fann,
                    default=_MISSING if finfo.is_required() else finfo.get_default(call_default_factory=True),
                    info=finfo_marker or Flag(),
                    owner=p.name,
                    owner_model=model,
                    description=finfo.description,
                ))
            continue

        if isinstance(info, Arg):
            kind = "arg"
        elif isinstance(info, Flag) or strip_optional(annotation) is bool:
            kind = "flag"
        else:
            kind = "arg" if p.default is _MISSING else "flag"
        default = p.default
        if kind == "flag" and default is _MISSING and strip_optional(annotation) is bool:
            default = False
        specs.append(ParamSpec(name=p.name, kind=kind, annotation=annotation, default=default, info=info or ParamInfo()))

    seen: dict[str, str] = {}
    for s in specs:
        for spelling in (s.flag if s.kind == "flag" else s.name, *s.aliases):
            if spelling in seen:
                raise DefinitionError(f"{where}: {spelling} is defined twice")
            seen[spelling] = s.name
    args = [s for s in specs if s.kind == "arg"]
    for s in args[:-1]:
        if s.is_list:
            raise DefinitionError(f"{where}: only the last positional argument may be a list ({s.name})")
    return specs


# ---------------------------------------------------------------------------
# Parsing


@dataclass
class Controls:
    """Built-in per-command flags handled by the framework."""

    help: bool = False
    fields: str | None = None
    format: str | None = None
    full: bool = False


@dataclass
class ControlSet:
    fields: bool = False
    format: bool = False
    full: bool = False

    def flags(self) -> list[str]:
        return [f for f, on in (("--fields", self.fields), ("--format", self.format), ("--full", self.full)) if on]


def _take_value(tokens: list[str], i: int, name: str, has_eq: str, value: str, usage: str) -> tuple[str, int]:
    """Value for flag ``name``: inline (``--x=v``) or the next token. Returns ``(value, next_index)``."""
    if has_eq:
        return value, i
    if i >= len(tokens):
        raise UsageError(f"flag {name} requires a value", hint=f"usage: {usage}")
    return tokens[i], i + 1


def _first_error(exc: ValidationError) -> ErrorDetails:
    return exc.errors(include_url=False)[0]


def _label(spec: ParamSpec, style: Style) -> str:
    return spec.display if style == "cli" else spec.name


def _invalid(spec: ParamSpec, raw: object, err: ErrorDetails, style: Style) -> UsageError:
    shown = ",".join(map(str, cast("list[object]", raw))) if isinstance(raw, list) else raw
    opts = choices(spec.annotation)
    hint = f"expected one of {', '.join(opts)} (got {shown})" if opts else f"{err['msg']} (got {shown})"
    return UsageError(f"invalid value for {_label(spec, style)}", hint=hint)


def parse_argv(
    tokens: list[str], specs: list[ParamSpec], controls: ControlSet, usage: str
) -> tuple[dict[str, Any], Controls]:
    flag_map: dict[str, ParamSpec] = {}
    renamed: dict[str, str] = {}
    for s in specs:
        if s.kind == "flag":
            flag_map[s.flag] = s
            for a in s.aliases:
                flag_map[a] = s
            for old in s.old_names:
                renamed[old] = s.flag
    visible = [s.flag for s in specs if s.kind == "flag" and not s.hidden] + controls.flags()

    ctl = Controls()
    raw: dict[str, Any] = {}
    positionals: list[str] = []
    i = 0
    only_positional = False
    while i < len(tokens):
        tok = tokens[i]
        i += 1
        if only_positional or not tok.startswith("-") or tok == "-" or _NUMBER.match(tok):
            positionals.append(tok)
            continue
        if tok == "--":
            only_positional = True
            continue
        name, has_eq, value = tok.partition("=")

        if name in ("--help", "-h"):
            ctl.help = True
            continue
        if name == "--fields" and controls.fields:
            ctl.fields, i = _take_value(tokens, i, name, has_eq, value, usage)
            continue
        if name == "--format" and controls.format:
            ctl.format, i = _take_value(tokens, i, name, has_eq, value, usage)
            continue
        if name == "--full" and controls.full:
            ctl.full = True
            continue

        spec = flag_map.get(name)
        negate = False
        if spec is None and name.startswith("--no-"):
            candidate = flag_map.get("--" + name[5:])
            if candidate is not None and candidate.is_bool:
                spec, negate = candidate, True
        if spec is None:
            if name in renamed:
                hint = f"{name} was renamed to {renamed[name]}"
            else:
                close = difflib.get_close_matches(name, visible, n=1)
                hint = f"did you mean {close[0]}?" if close else None
            raise UsageError(f"unknown flag {name}", hint=hint, flags=visible)

        if spec.is_bool:
            raw[spec.name] = value if has_eq else (not negate)
        elif spec.is_list:
            joined, i = _take_value(tokens, i, name, has_eq, value, usage)
            raw.setdefault(spec.name, []).extend(v for v in joined.split(",") if v)
        else:
            raw[spec.name], i = _take_value(tokens, i, name, has_eq, value, usage)

    arg_specs = [s for s in specs if s.kind == "arg"]
    for s in arg_specs:
        if not positionals:
            break
        if s.is_list:
            raw[s.name] = positionals
            positionals = []
        else:
            raw[s.name] = positionals.pop(0)
    if ctl.help:
        return {}, ctl
    if positionals:
        raise UsageError(f"unexpected argument {positionals[0]}", hint=f"usage: {usage}")
    return convert(specs, raw, usage=usage), ctl


def convert(specs: list[ParamSpec], raw: dict[str, Any], *, usage: str = "", style: Style = "cli") -> dict[str, Any]:
    """Validate raw values (strings from argv, or Python values from a tool call).

    Returns the keyword arguments for the command function, with pydantic-model
    parameters rebuilt from their fields. ``style`` picks how errors name
    parameters: ``--flag`` for the CLI, ``name`` for tool calls.
    """
    hint = f"usage: {usage}" if usage else None
    values: dict[str, Any] = {}
    models: dict[str, dict[str, Any]] = {}
    for s in specs:
        if s.owner is not None:
            if s.name in raw:
                models.setdefault(s.owner, {})[s.name] = raw[s.name]
            continue
        if s.name not in raw:
            if s.required:
                what = "argument" if s.kind == "arg" or style == "tool" else "flag"
                raise UsageError(f"missing required {what} {_label(s, style)}", hint=hint)
            values[s.name] = s.default
            continue
        try:
            values[s.name] = s.adapter.validate_python(raw[s.name])
        except ValidationError as exc:
            raise _invalid(s, raw[s.name], _first_error(exc), style) from None

    for owner, model in {s.owner: s.owner_model for s in specs if s.owner}.items():
        assert model is not None
        data = models.get(owner, {})
        try:
            values[owner] = model.model_validate(data)
        except ValidationError as exc:
            err = _first_error(exc)
            fname = str(err["loc"][0]) if err["loc"] else ""
            spec = next((s for s in specs if s.owner == owner and s.name == fname), None)
            if spec is None:
                raise UsageError(f"invalid input: {err['msg']}") from None
            if err["type"] == "missing":
                what = "flag" if style == "cli" else "argument"
                raise UsageError(f"missing required {what} {_label(spec, style)}", hint=hint) from None
            raise _invalid(spec, data.get(fname), err, style) from None
    return values
