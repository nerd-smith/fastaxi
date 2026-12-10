from __future__ import annotations

import functools
import inspect
import logging
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, cast

from .parsing import DEFAULT_PAGE_SIZE

if TYPE_CHECKING:
    from .axi import Command, Group
    from .params import ParamSpec


@dataclass
class DocInfo:
    """What ``parse_docstring`` extracts from a docstring."""

    summary: str = ""
    description: str = ""
    params: dict[str, str] = field(default_factory=dict)
    examples: list[str] = field(default_factory=list)


@functools.cache
def parse_docstring(fn: Callable[..., Any]) -> DocInfo:
    """Summary, description, parameter help and examples from ``fn``'s docstring.

    Google, NumPy and Sphinx styles are understood. Results are cached.
    """
    docstring = inspect.getdoc(fn)
    if not docstring:
        return DocInfo()

    import griffe

    # griffe logs warnings such as "no type annotation for parameter"; we
    # validate parameters ourselves, so keep its logger quiet while parsing.
    logger = logging.getLogger("griffe")
    previous = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        # "max_sections" tries each style and keeps the richest parse; the default
        # heuristics miss Sphinx-style ":param x:" docstrings.
        _style, sections = griffe.infer_docstring_style(
            griffe.Docstring(docstring),
            method="max_sections",
        )
        if sections is None:
            sections = griffe.Docstring(docstring, parser="google").parse()
    finally:
        logger.setLevel(previous)

    info = DocInfo()
    texts: list[str] = []
    for section in sections:
        if isinstance(section, griffe.DocstringSectionText):
            texts.append(section.value.strip())
        elif isinstance(
            section,
            (
                griffe.DocstringSectionParameters,
                griffe.DocstringSectionOtherParameters,
            ),
        ):
            for param in section.value:
                info.params[param.name] = " ".join(param.description.split())
        elif isinstance(section, griffe.DocstringSectionExamples):
            # griffe annotates the first element with a Literal of enum members that
            # type checkers cannot resolve; only the text matters here.
            for _sub_kind, text in cast(
                "list[tuple[object, str]]",
                section.value,
            ):
                info.examples.extend(
                    line.strip() for line in text.splitlines() if line.strip()
                )

    body = "\n\n".join(text for text in texts if text)
    summary, _, description = body.partition("\n\n")
    info.summary = " ".join(summary.split())
    info.description = description.strip()
    return info


# -- help text ---------------------------------------------------------------


def tilde(path: str) -> str:
    """``path`` with the home directory shortened to ``~``."""
    home = os.path.expanduser("~")
    if home and home != "~" and path.startswith(home + os.sep):
        return "~" + path[len(home) :]
    return path


def display_bin(argv0: str, fallback: str) -> str:
    """Path of the running executable with $HOME shortened to ~."""
    if not argv0 or argv0.endswith(("__main__.py", "-c")):
        return fallback
    return tilde(
        os.path.abspath(argv0)
        if os.sep in argv0
        else (shutil.which(argv0) or argv0),
    )


def _docs_stripped_notice() -> str:
    if sys.flags.optimize >= 2:
        return (
            "note: running with python -OO, so docstring help is unavailable\n"
        )
    return ""


def param_help(cmd: Command, spec: ParamSpec) -> str:
    """Help for one parameter: ``Arg``/``Flag`` help, else the docstring, else the pydantic field description."""
    if spec.info.help:
        return spec.info.help
    documented = parse_docstring(cmd.fn).params.get(spec.name)
    return documented or spec.description or ""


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
    width = max((len(label) for label, _ in rows), default=0)
    return [
        f"  {label.ljust(width)}  {description}".rstrip()
        for label, description in rows
    ]


def command_help(cmd: Command) -> str:
    """``--help`` text for a command."""
    docstring = parse_docstring(cmd.fn)
    summary = cmd.summary
    lines = [
        f"{cmd.full_name} - {summary}" if summary else cmd.full_name,
        "",
        f"usage: {cmd.usage()}",
    ]
    if docstring.description:
        lines += ["", docstring.description]

    args = [spec for spec in cmd.params if spec.kind == "arg"]
    if args:
        lines += ["", "arguments:"]
        lines += _table(
            [(spec.display, param_help(cmd, spec)) for spec in args],
        )

    rows: list[tuple[str, str]] = []
    for spec in cmd.params:
        if spec.kind != "flag" or spec.hidden:
            continue
        label = ", ".join((spec.flag, *spec.aliases))
        if spec.placeholder():
            label += " " + spec.placeholder()
        description = param_help(cmd, spec).rstrip(".")
        default = _default_text(spec.default)
        if spec.required:
            description = (description + " (required)").strip()
        elif default is not None:
            description = (description + f" (default: {default})").strip()
        rows.append((label, description))
    plan = cmd.plan
    extra: list[str] = []
    if cmd.controls.fields:
        rows.append(
            (
                "--fields <a,b,...|all>",
                f"Fields to show (default: {','.join(plan.defaults)})",
            ),
        )
        other_fields = [
            field_name
            for field_name in plan.fields
            if field_name not in plan.defaults
        ]
        if other_fields:
            extra.append(f"available fields: {','.join(plan.fields)}")
    if cmd.controls.format:
        rows.append(
            ("--format <csv|toon>", f"Output format (default: {plan.format})"),
        )
    if cmd.controls.full:
        rows.append(("--full", "Show long text without truncation"))
    if cmd.controls.paginate:
        rows.append(
            ("--limit <n>", f"Rows to show (default: {DEFAULT_PAGE_SIZE})"),
        )
        rows.append(("--offset <n>", "Rows to skip (default: 0)"))
    if rows:
        lines += ["", "flags:"] + _table(rows)
    if extra:
        lines += [""] + extra

    examples = [
        cmd.parent.root.fill_bin(example)
        for example in (cmd.examples or docstring.examples)
    ]
    if examples:
        lines += ["", "examples:"] + [f"  {example}" for example in examples]
    return _docs_stripped_notice() + "\n".join(lines) + "\n"


def group_help(group: Group) -> str:
    """``--help`` text for a group or the app: its commands and flags."""
    root = group.root
    title = group.full_name
    description = group.help or (root.description if group is root else "")
    lines = [
        f"{title} - {description}" if description else title,
        "",
        f"usage: {title} <command> [flags]",
        "",
        "commands:",
    ]
    lines += _table(
        [(name, child.summary) for name, child in group.all_children().items()],
    )
    lines += ["", "flags:"]
    flag_rows = [("--help, -h", "Show help")]
    if group is root:
        flag_rows.append(("--version, -v, -V", "Show version"))
    lines += _table(flag_rows)
    lines.append("")
    if group is root and root.home_command is not None:
        lines.append(
            f"Run `{root.name}` with no arguments for a live overview.",
        )
    lines.append(f"Run `{title} <command> --help` for a command's flags.")
    return _docs_stripped_notice() + "\n".join(lines) + "\n"
