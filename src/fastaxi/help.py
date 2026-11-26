"""Concise, consistent --help text."""

from __future__ import annotations

import inspect
import os
import shutil
import sys
from enum import Enum
from typing import TYPE_CHECKING, Any, cast

from .docs import parse_docstring

if TYPE_CHECKING:
    from .app import Command, Group
    from .params import ParamSpec


def display_bin(argv0: str, fallback: str) -> str:
    """Path of the running executable with $HOME shortened to ~."""
    if not argv0 or argv0.endswith(("__main__.py", "-c")):
        return fallback
    path = os.path.abspath(argv0) if os.sep in argv0 else (shutil.which(argv0) or argv0)
    home = os.path.expanduser("~")
    if home and home != "~" and path.startswith(home + os.sep):
        path = "~" + path[len(home):]
    return path


def _docs_stripped_notice() -> str:
    if sys.flags.optimize >= 2:
        return "note: running with python -OO, so docstring help is unavailable\n"
    return ""


def command_summary(cmd: Command) -> str:
    return cmd.help or parse_docstring(cmd.fn).summary


def param_help(cmd: Command, spec: ParamSpec) -> str:
    if spec.info.help:
        return spec.info.help
    doc = parse_docstring(cmd.fn).params.get(spec.name)
    return doc or spec.description or ""


def _default_text(value: Any) -> str | None:
    if value is None or value is False or value is inspect.Parameter.empty:
        return None
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, (list, tuple)):
        items = cast("list[object] | tuple[object, ...]", value)
        return ",".join(map(str, items)) if items else None
    return str(value)


def _table(rows: list[tuple[str, str]]) -> list[str]:
    width = max((len(left) for left, _ in rows), default=0)
    return [f"  {left.ljust(width)}  {right}".rstrip() for left, right in rows]


def command_help(cmd: Command) -> str:
    doc = parse_docstring(cmd.fn)
    summary = command_summary(cmd)
    lines = [f"{cmd.full_name} - {summary}" if summary else cmd.full_name, "", f"usage: {cmd.usage()}"]
    if doc.description:
        lines += ["", doc.description]

    args = [s for s in cmd.params if s.kind == "arg"]
    if args:
        lines += ["", "arguments:"]
        lines += _table([(f"<{s.name}>", param_help(cmd, s)) for s in args])

    rows: list[tuple[str, str]] = []
    for s in cmd.params:
        if s.kind != "flag" or s.hidden:
            continue
        left = ", ".join((s.flag, *s.aliases))
        if s.metavar():
            left += " " + s.metavar()
        right = param_help(cmd, s).rstrip(".")
        default = _default_text(s.default)
        if s.required:
            right = (right + " (required)").strip()
        elif default is not None:
            right = (right + f" (default: {default})").strip()
        rows.append((left, right))
    plan = cmd.plan
    extra: list[str] = []
    if cmd.controls.fields:
        rows.append(("--fields <a,b,...|all>", f"Fields to show (default: {','.join(plan.defaults)})"))
        rest = [f for f in plan.fields if f not in plan.defaults]
        if rest:
            extra.append(f"available fields: {','.join(plan.fields)}")
    if cmd.controls.format:
        rows.append(("--format <csv|toon>", f"Output format (default: {plan.format})"))
    if cmd.controls.full:
        rows.append(("--full", "Show long text without truncation"))
    if rows:
        lines += ["", "flags:"] + _table(rows)
    if extra:
        lines += [""] + extra

    examples = [e.replace("{bin}", cmd.parent.root.name) for e in (cmd.examples or doc.examples)]
    if examples:
        lines += ["", "examples:"] + [f"  {e}" for e in examples]
    return _docs_stripped_notice() + "\n".join(lines) + "\n"


def _child_summary(child: Command | Group) -> str:
    from .app import Command

    if isinstance(child, Command):
        return command_summary(child)
    return child.help or ""


def group_help(group: Group) -> str:
    root = group.root
    title = group.full_name
    desc = group.help or (root.description if group is root else "")
    lines = [f"{title} - {desc}" if desc else title, "", f"usage: {title} <command> [flags]", "", "commands:"]
    lines += _table([(name, _child_summary(child)) for name, child in group.all_children().items()])
    lines += ["", "flags:"]
    flag_rows = [("--help, -h", "Show help")]
    if group is root:
        flag_rows.append(("--version, -v, -V", "Show version"))
    lines += _table(flag_rows)
    lines.append("")
    if group is root and root.home_command is not None:
        lines.append(f"Run `{root.name}` with no arguments for a live overview.")
    lines.append(f"Run `{title} <command> --help` for a command's flags.")
    return _docs_stripped_notice() + "\n".join(lines) + "\n"
