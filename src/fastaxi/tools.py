"""Expose an AXI as a single tool for agent frameworks.

``app.tool()`` returns one plain Python function that acts like the CLI: it
takes the command line as a string and returns the same TOON or CSV text the
CLI prints, for example::

    Agent(model, tools=[app.tool()])                          # PydanticAI
    [StructuredTool.from_function(app.tool())]                # LangChain
    [function_tool(app.tool())]                               # OpenAI Agents SDK

The function parses its argument exactly like the CLI does — the same
``shlex``-style splitting, flags and errors — so an agent that knows the tool's
help text can drive it without any adapter.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Callable
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .axi import AXI, Result

_NAME = re.compile(r"[^A-Za-z0-9_]+")


def _tool_name(name: str) -> str:
    """Turn an app name into a valid Python identifier for the tool function.

    Args:
        name: The app's name, as typed on the command line.

    Returns:
        A valid identifier, e.g. ``"todo-axi"`` becomes ``"todo_axi"``.
    """
    tool = _NAME.sub("_", name).strip("_")
    if not tool or tool[0].isdigit():
        tool = "t_" + tool
    return tool[:64]


def _docstring(app: AXI) -> str:
    """Build the tool's docstring: what it does and which commands it runs.

    Args:
        app: The app to describe.

    Returns:
        A Google-style docstring listing the app's commands. The command lines
        are deliberately not indented under a colon-terminated header: griffe
        parses such blocks as admonitions, which frameworks drop.
    """
    summary = app.description or f"Run {app.name}."
    lines = [
        summary,
        "",
        "Pass the command line arguments as one string, exactly as a shell would",
        "receive them; an empty string runs the overview.",
        "",
        f"usage: {app.name} <command> [flags]",
    ]
    for cmd in app.commands(builtins=False):
        if cmd.name:
            lines.append(f"{cmd.full_name} - {cmd.summary}")
    lines += [
        "",
        "Args:",
        "    command: The arguments to run, as one string.",
        "",
        "Returns:",
        "    The CLI's text output, with totals and suggested next steps.",
    ]
    return "\n".join(lines)


def _text(result: Result) -> str:
    """Join a captured run's output into the text the tool returns.

    Args:
        result: What ``AXI.invoke`` captured.

    Returns:
        The CLI's stdout, with its stderr (totals, next-step hints, errors)
        appended when present.
    """
    body = result.stdout.rstrip("\n")
    err = result.stderr.rstrip("\n")
    return f"{body}\n{err}" if err else body


def build_tool(app: AXI) -> Callable[[str], str]:
    """Build the tool for ``AXI.tool()``; see that method for details.

    Args:
        app: The app to expose as one tool.

    Returns:
        A function named after the app, taking the CLI's arguments as a string
        and returning the CLI's text output.
    """

    def tool(command: str = "") -> str:
        """Run the tool's CLI and return its output."""
        return _text(app.invoke(command))

    name = _tool_name(app.name)
    tool.__name__ = tool.__qualname__ = name
    tool.__doc__ = _docstring(app)
    tool.__module__ = __name__
    tool.__annotations__ = {"command": str, "return": str}
    tool.__signature__ = inspect.Signature(
        [
            inspect.Parameter(
                "command",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                default="",
                annotation=str,
            ),
        ],
        return_annotation=str,
    )
    return tool
