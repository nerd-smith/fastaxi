"""Use an AXI's commands as tools in agent frameworks.

``app.tools()`` returns one plain Python function per command. Each has a real
signature, type hints and a Google-style docstring, which is what agent
frameworks read when they turn a function into a tool, for example::

    Agent(model, tools=app.tools())                          # PydanticAI
    [StructuredTool.from_function(t) for t in app.tools()]   # LangChain
    [function_tool(t) for t in app.tools()]                  # OpenAI Agents SDK

A tool takes the same arguments as the CLI command (pydantic-model parameters
are flattened into their fields, as on the CLI) and returns the same TOON or
CSV text the CLI prints. For frameworks that want a raw JSON schema instead,
``tool_spec(fn)`` gives the name, description and parameter schema.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, Field, create_model

from .errors import AxiError, DefinitionError, UsageError, did_you_mean
from .help import param_help, parse_docstring
from .parsing import convert
from .rendering import Rendered, encode
from .response import Extras

if TYPE_CHECKING:
    from .axi import AXI, Command

ErrorMode = Literal["return", "raise"]
_NAME = re.compile(r"[^A-Za-z0-9_]+")


class AxiToolError(Exception):
    """Raised by tools built with ``errors="raise"``. ``str(exc)`` is the AXI error text."""


@dataclass(frozen=True)
class ToolSpec:
    """What a raw tool-calling API needs: name, description and a JSON schema."""

    name: str
    description: str
    parameters: dict[str, Any]
    command: str  # the CLI equivalent, e.g. "todo-axi list"


def tool_spec(fn: Callable[..., Any]) -> ToolSpec:
    """The ``ToolSpec`` of a tool built by ``AXI.tools()``. Raises ``TypeError`` for any other function."""
    spec = getattr(fn, "__axi_tool__", None)
    if not isinstance(spec, ToolSpec):
        raise TypeError(f"{fn!r} was not built by AXI.tools()")
    return spec


# -- building -------------------------------------------------------------------


def _tool_name(prefix: str, cmd: Command) -> str:
    parts = [prefix, *cmd.path.split()] if cmd.name else [prefix, "home"]
    name = "_".join(_NAME.sub("_", part) for part in parts if part).strip("_")
    if not name or name[0].isdigit():
        name = "t_" + name
    return name[:64]


@dataclass
class _Param:
    name: str
    annotation: Any
    default: Any
    help: str


def _params(cmd: Command) -> list[_Param]:
    out = [
        _Param(
            spec.name,
            spec.annotation,
            spec.default,
            param_help(cmd, spec).rstrip("."),
        )
        for spec in cmd.params
        if not spec.hidden
    ]
    plan = cmd.plan
    if cmd.controls.fields:
        other_fields = [
            field_name
            for field_name in plan.fields
            if field_name not in plan.defaults
        ]
        extra = (
            f"; also available: {', '.join(other_fields)}"
            if other_fields
            else ""
        )
        out.append(
            _Param(
                "fields",
                list[str] | None,
                None,
                f'Fields to return (default: {", ".join(plan.defaults)}{extra}), or ["all"]',
            ),
        )
    if cmd.controls.full:
        out.append(
            _Param("full", bool, False, "Return long text without truncation"),
        )
    return out


def _docstring(cmd: Command, params: list[_Param], tool_name: str) -> str:
    docstring = parse_docstring(cmd.fn)
    summary = cmd.summary or f"Run {cmd.full_name}"
    if not cmd.name:
        summary = (
            f"{summary.rstrip('.')}. Call this first to see the current state."
        )
    lines = [summary]
    if docstring.description:
        lines += ["", docstring.description]
    lines += [
        "",
        (
            f"CLI equivalent: `{cmd.full_name}`. Commands suggested in the output map to tools "
            f"named like this one ({tool_name})."
        ),
    ]
    if params:
        lines += ["", "Args:"]
        lines += [
            f"    {param.name}: {param.help or param.name}." for param in params
        ]
    lines += [
        "",
        "Returns:",
        "    The result as compact TOON or CSV text, with totals and suggested next steps.",
    ]
    return "\n".join(lines)


def _signature(
    params: list[_Param],
) -> tuple[inspect.Signature, dict[str, Any]]:
    parameters: list[inspect.Parameter] = []
    annotations: dict[str, Any] = {}
    for param in params:
        annotation = (
            Annotated[param.annotation, Field(description=param.help)]
            if param.help
            else param.annotation
        )
        annotations[param.name] = annotation
        parameters.append(
            inspect.Parameter(
                param.name,
                inspect.Parameter.KEYWORD_ONLY,
                default=param.default,
                annotation=annotation,
            ),
        )
    annotations["return"] = str
    return inspect.Signature(parameters, return_annotation=str), annotations


def _schema(name: str, params: list[_Param]) -> dict[str, Any]:
    fields: dict[str, Any] = {
        param.name: (
            param.annotation,
            Field(description=param.help or None)
            if param.default is inspect.Parameter.empty
            else Field(default=param.default, description=param.help or None),
        )
        for param in params
    }
    model: type[BaseModel] = create_model(f"{name}_args", **fields)
    return model.model_json_schema()


# -- running --------------------------------------------------------------------


def _prepare(
    cmd: Command,
    kwargs: dict[str, Any],
) -> tuple[dict[str, Any], list[str] | None, bool]:
    controls = {
        control
        for control, enabled in (
            ("fields", cmd.controls.fields),
            ("full", cmd.controls.full),
        )
        if enabled
    }
    allowed = {spec.name for spec in cmd.params if not spec.hidden} | controls
    unknown = sorted(set(kwargs) - allowed)
    if unknown:
        raise UsageError(
            f"unknown argument {unknown[0]}",
            hint=did_you_mean(unknown[0], sorted(allowed)),
            arguments=sorted(allowed),
        )
    raw = {key: value for key, value in kwargs.items() if key not in controls}
    values = convert(cmd.params, raw, style="tool")
    fields_arg = kwargs.get("fields") if cmd.controls.fields else None
    fields = cmd.plan.resolve_fields(
        ",".join(fields_arg) if fields_arg else None,
    )
    return values, fields, bool(kwargs.get("full", False))


def _text(rendered: Rendered) -> str:
    body = rendered.stdout.rstrip("\n")
    return f"{body}\n{rendered.stderr.rstrip()}" if rendered.stderr else body


def _finish(
    cmd: Command,
    tool_name: str,
    result: object,
    extras: Extras,
    fields: list[str] | None,
    full: bool,
) -> str:
    rendered = cmd.render(
        result,
        extras,
        fields=fields,
        full=full,
        full_command=f"call {tool_name} again with full=true",
    )
    return _text(rendered)


def _failure(exc: Exception, errors: ErrorMode) -> str:
    if isinstance(exc, AxiError):
        text = encode(exc.to_dict()).rstrip()
    else:
        text = encode(
            {"error": f"internal error ({type(exc).__name__})"},
        ).rstrip()
    if errors == "raise":
        raise AxiToolError(text) from exc
    return text


def _make_tool(
    cmd: Command,
    tool_name: str,
    errors: ErrorMode,
) -> Callable[..., Any]:
    if inspect.iscoroutinefunction(cmd.fn):

        async def async_tool(**kwargs: Any) -> str:
            try:
                values, fields, full = _prepare(cmd, kwargs)
                result, extras = await cmd.ainvoke(values)
                return _finish(cmd, tool_name, result, extras, fields, full)
            except Exception as exc:  # noqa: BLE001 - the tool's error boundary
                return _failure(exc, errors)

        return async_tool

    def tool(**kwargs: Any) -> str:
        try:
            values, fields, full = _prepare(cmd, kwargs)
            result, extras = cmd.invoke(values)
            return _finish(cmd, tool_name, result, extras, fields, full)
        except Exception as exc:  # noqa: BLE001 - the tool's error boundary
            return _failure(exc, errors)

    return tool


def build_tools(
    app: AXI,
    *,
    prefix: str | None = None,
    include: list[str] | None = None,
    exclude: list[str] | None = None,
    home: bool = True,
    errors: ErrorMode = "return",
) -> list[Callable[..., Any]]:
    """Build the tools for ``AXI.tools()``; see that method for the options."""
    prefix = app.name if prefix is None else prefix
    commands = [
        command_path
        for command_path in app.commands(builtins=False)
        if home or command_path is not app.home_command
    ]
    wanted = (
        {" ".join(command_path.split()) for command_path in include}
        if include
        else None
    )
    skipped = {" ".join(command_path.split()) for command_path in exclude or []}

    tools: list[Callable[..., Any]] = []
    seen: set[str] = set()
    for cmd in commands:
        path = cmd.path or "home"
        if (wanted is not None and path not in wanted) or path in skipped:
            continue
        name = _tool_name(prefix, cmd)
        if name in seen:
            raise DefinitionError(
                f"two commands map to the tool name {name!r}; pass prefix= or exclude=",
            )
        seen.add(name)
        params = _params(cmd)
        fn = _make_tool(cmd, name, errors)
        signature, annotations = _signature(params)
        docstring = _docstring(cmd, params, name)
        fn.__name__ = fn.__qualname__ = name
        fn.__doc__ = docstring
        fn.__signature__ = signature  # type: ignore[attr-defined]
        fn.__annotations__ = annotations
        fn.__module__ = getattr(cmd.fn, "__module__", __name__)
        description = docstring.split("\n\nArgs:")[0].split("\n\nReturns:")[0]
        spec = ToolSpec(name, description, _schema(name, params), cmd.full_name)
        fn.__axi_tool__ = spec  # type: ignore[attr-defined]
        tools.append(fn)
    return tools
