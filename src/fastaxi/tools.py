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

import difflib
import inspect
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, Field, create_model

from .errors import AxiError, DefinitionError, UsageError
from .params import ParamSpec, convert
from .render import Rendered, encode, render
from .response import Extras, collecting

if TYPE_CHECKING:
    from .app import AXI, Command, Group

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
    spec = getattr(fn, "__axi_tool__", None)
    if not isinstance(spec, ToolSpec):
        raise TypeError(f"{fn!r} was not built by AXI.tools()")
    return spec


# -- building -------------------------------------------------------------------


def _walk(group: Group) -> Iterator[Command]:
    from .app import Group

    for child in group.children.values():  # user commands only: no setup
        if isinstance(child, Group):
            yield from _walk(child)
        else:
            yield child


def _tool_name(prefix: str, cmd: Command) -> str:
    parts = [prefix, *cmd.full_name.split()[1:]] if cmd.name else [prefix, "home"]
    name = "_".join(_NAME.sub("_", p) for p in parts if p).strip("_")
    if not name or name[0].isdigit():
        name = "t_" + name
    return name[:64]


def _param_help(cmd: Command, spec: ParamSpec) -> str:
    from .help import param_help

    return param_help(cmd, spec).rstrip(".")


@dataclass
class _Param:
    name: str
    annotation: Any
    default: Any
    help: str


def _params(cmd: Command) -> list[_Param]:
    out = [
        _Param(s.name, s.annotation, s.default, _param_help(cmd, s))
        for s in cmd.params
        if not s.hidden
    ]
    plan = cmd.plan
    if cmd.controls.fields:
        rest = [f for f in plan.fields if f not in plan.defaults]
        extra = f"; also available: {', '.join(rest)}" if rest else ""
        out.append(_Param(
            "fields",
            list[str] | None,
            None,
            f"Fields to return (default: {', '.join(plan.defaults)}{extra}), or [\"all\"]",
        ))
    if cmd.controls.full:
        out.append(_Param("full", bool, False, "Return long text without truncation"))
    return out


def _docstring(cmd: Command, params: list[_Param], tool_name: str) -> str:
    from .docs import parse_docstring
    from .help import command_summary

    doc = parse_docstring(cmd.fn)
    summary = command_summary(cmd) or (doc.summary or f"Run {cmd.full_name}")
    if not cmd.name:
        summary = f"{summary.rstrip('.')}. Call this first to see the current state."
    lines = [summary]
    if doc.description:
        lines += ["", doc.description]
    lines += [
        "",
        (
            f"CLI equivalent: `{cmd.full_name}`. Commands suggested in the output map to tools "
            f"named like this one ({tool_name})."
        ),
    ]
    if params:
        lines += ["", "Args:"]
        lines += [f"    {p.name}: {p.help or p.name}." for p in params]
    lines += [
        "",
        "Returns:",
        "    The result as compact TOON or CSV text, with totals and suggested next steps.",
    ]
    return "\n".join(lines)


def _signature(params: list[_Param]) -> tuple[inspect.Signature, dict[str, Any]]:
    parameters: list[inspect.Parameter] = []
    annotations: dict[str, Any] = {}
    for p in params:
        annotation = Annotated[p.annotation, Field(description=p.help)] if p.help else p.annotation
        annotations[p.name] = annotation
        parameters.append(inspect.Parameter(p.name, inspect.Parameter.KEYWORD_ONLY, default=p.default,
                                            annotation=annotation))
    annotations["return"] = str
    return inspect.Signature(parameters, return_annotation=str), annotations


def _schema(name: str, params: list[_Param]) -> dict[str, Any]:
    fields: dict[str, Any] = {
        p.name: (p.annotation, Field(description=p.help or None) if p.default is inspect.Parameter.empty
                 else Field(default=p.default, description=p.help or None))
        for p in params
    }
    model: type[BaseModel] = create_model(f"{name}_args", **fields)
    return model.model_json_schema()


# -- running --------------------------------------------------------------------


def _prepare(cmd: Command, kwargs: dict[str, Any]) -> tuple[dict[str, Any], list[str] | None, bool]:
    controls = {c for c, on in (("fields", cmd.controls.fields), ("full", cmd.controls.full)) if on}
    allowed = {s.name for s in cmd.params if not s.hidden} | controls
    unknown = sorted(set(kwargs) - allowed)
    if unknown:
        close = difflib.get_close_matches(unknown[0], sorted(allowed), n=1)
        raise UsageError(
            f"unknown argument {unknown[0]}",
            hint=f"did you mean {close[0]}?" if close else None,
            arguments=sorted(allowed),
        )
    raw = {k: v for k, v in kwargs.items() if k not in controls}
    values = convert(cmd.params, raw, style="tool")
    fields_arg = kwargs.get("fields") if cmd.controls.fields else None
    fields = cmd.plan.resolve_fields(",".join(fields_arg) if fields_arg else None)
    return values, fields, bool(kwargs.get("full", False))


def _text(rendered: Rendered) -> str:
    body = rendered.stdout.rstrip("\n")
    return f"{body}\n{rendered.stderr.rstrip()}" if rendered.stderr else body


def _finish(
    cmd: Command, tool_name: str, result: object, extras: Extras, fields: list[str] | None, full: bool
) -> str:
    rendered = render(
        result,
        cmd.plan,
        cmd.finish_extras(extras),
        fmt=cmd.plan.format,
        fields=fields,
        full=full,
        full_command=f"call {tool_name} again with full=true",
    )
    return _text(rendered)


def _failure(exc: Exception, errors: ErrorMode) -> str:
    if isinstance(exc, AxiError):
        text = encode(exc.to_dict()).rstrip()
    else:
        text = encode({"error": f"internal error ({type(exc).__name__})"}).rstrip()
    if errors == "raise":
        raise AxiToolError(text) from exc
    return text


def _make_tool(cmd: Command, tool_name: str, errors: ErrorMode) -> Callable[..., Any]:
    if inspect.iscoroutinefunction(cmd.fn):

        async def async_tool(**kwargs: Any) -> str:
            try:
                values, fields, full = _prepare(cmd, kwargs)
                with collecting(cmd.new_extras()) as extras:
                    result = await cmd.fn(**values)
                return _finish(cmd, tool_name, result, extras, fields, full)
            except Exception as exc:  # noqa: BLE001 - the tool's error boundary
                return _failure(exc, errors)

        return async_tool

    def tool(**kwargs: Any) -> str:
        try:
            values, fields, full = _prepare(cmd, kwargs)
            with collecting(cmd.new_extras()) as extras:
                result = cmd.fn(**values)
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
    prefix = app.name if prefix is None else prefix
    commands: list[Command] = ([app.home_command] if home and app.home_command else []) + list(_walk(app))
    wanted = {" ".join(c.split()) for c in include} if include else None
    skipped = {" ".join(c.split()) for c in exclude or []}

    tools: list[Callable[..., Any]] = []
    seen: set[str] = set()
    for cmd in commands:
        path = " ".join(cmd.full_name.split()[1:]) or "home"
        if (wanted is not None and path not in wanted) or path in skipped:
            continue
        name = _tool_name(prefix, cmd)
        if name in seen:
            raise DefinitionError(f"two commands map to the tool name {name!r}; pass prefix= or exclude=")
        seen.add(name)
        params = _params(cmd)
        fn = _make_tool(cmd, name, errors)
        signature, annotations = _signature(params)
        doc = _docstring(cmd, params, name)
        fn.__name__ = fn.__qualname__ = name
        fn.__doc__ = doc
        fn.__signature__ = signature  # type: ignore[attr-defined]
        fn.__annotations__ = annotations
        fn.__module__ = getattr(cmd.fn, "__module__", __name__)
        description = doc.split("\n\nArgs:")[0].split("\n\nReturns:")[0]
        fn.__axi_tool__ = ToolSpec(name, description, _schema(name, params), cmd.full_name)  # type: ignore[attr-defined]
        tools.append(fn)
    return tools
