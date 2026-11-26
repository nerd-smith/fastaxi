"""The ``AXI`` application: command registry, dispatch and the error boundary."""

from __future__ import annotations

import asyncio
import difflib
import inspect
import io
import os
import shlex
import sys
import traceback
import warnings
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any, Literal, NoReturn, TypeAlias, TypeVar, get_type_hints, overload

from .errors import AxiError, DefinitionError, UsageError
from .params import ControlSet, ParamSpec, build_params, parse_argv
from .render import encode, render
from .response import Extras, collecting
from .schema import FORMATS, MAX_DEFAULT_FIELDS, OutputPlan, build_plan

VERSION_FLAGS = ("--version", "-v", "-V")

F = TypeVar("F", bound=Callable[..., Any])


@dataclass
class Result:
    """What ``AXI.invoke`` captured from one run."""

    stdout: str
    stderr: str
    exit_code: int


Invoke: TypeAlias = Callable[..., Result]
"""The type of ``AXI.invoke``; use it to annotate pytest fixtures."""


class Command:
    def __init__(
        self,
        fn: Callable[..., Any],
        name: str,
        parent: Group,
        *,
        help: str | None = None,
        examples: Sequence[str] | None = None,
        response_format: str | None = None,
        default_fields: Sequence[str] | None = None,
        max_default_fields: int = MAX_DEFAULT_FIELDS,
        items_key: str | None = None,
        next_steps: Sequence[str] | None = None,
        empty: str | None = None,
        is_home: bool = False,
    ) -> None:
        self.fn = fn
        self.name = name
        self.parent = parent
        self.help = help
        self.examples = list(examples or [])
        self.next_steps = list(next_steps or [])
        self.empty = empty
        where = f"command {self.full_name!r}" if not is_home else "home view"
        self.params: list[ParamSpec] = build_params(fn, where)
        try:
            return_type = get_type_hints(fn, include_extras=True).get("return", inspect.Signature.empty)
        except NameError as exc:
            raise DefinitionError(f"{where}: cannot resolve return type ({exc})") from exc
        root = parent.root
        self.plan: OutputPlan = build_plan(
            return_type,
            where=where,
            response_format=response_format,
            app_format=root.response_format,
            default_fields=list(default_fields) if default_fields else None,
            max_default_fields=max_default_fields,
            items_key=items_key,
            is_home=is_home,
        )
        self.controls = ControlSet(
            fields=self.plan.supports_fields,
            format=root.format_flag and self.plan.csv_ok and not is_home,
            full=bool(self.plan.truncate),
        )
        taken = {s.flag for s in self.params} | {a for s in self.params for a in s.aliases}
        clash = taken & set(self.controls.flags())
        if clash:
            raise DefinitionError(f"{where}: {', '.join(sorted(clash))} is reserved by fastaxi")

    @property
    def full_name(self) -> str:
        return " ".join(p for p in (self.parent.full_name, self.name) if p)

    def usage(self) -> str:
        parts = [self.full_name]
        for s in self.params:
            if s.kind == "arg":
                token = f"<{s.name}>" + ("..." if s.is_list else "")
                parts.append(token if s.required else f"[{token}]")
            elif s.required:
                parts.append(f"{s.flag} {s.metavar()}".strip())
        if any(s.kind == "flag" and not s.required for s in self.params) or self.controls.flags():
            parts.append("[flags]")
        return " ".join(parts)

    def new_extras(self) -> Extras:
        """The decorator's static extras, which the command can add to while it runs."""
        return Extras(default_next_steps=list(self.next_steps), empty=self.empty)

    def finish_extras(self, extras: Extras) -> Extras:
        name = self.parent.root.name
        extras.next_steps = [step.replace("{bin}", name) for step in extras.next_steps]
        extras.default_next_steps = [step.replace("{bin}", name) for step in extras.default_next_steps]
        if extras.empty is not None:
            extras.empty = extras.empty.replace("{bin}", name)
        return extras

    def invoke(self, values: dict[str, Any]) -> tuple[Any, Extras]:
        """Call the command. Returns its result and the extras it added via ``fastaxi.response``."""
        with collecting(self.new_extras()) as extras:
            result = self.fn(**values)
            if inspect.iscoroutine(result):
                result = asyncio.run(result)  # the task shares `extras`, so its changes are kept
        return result, self.finish_extras(extras)


class Group:
    def __init__(self, name: str, parent: Group | None, help: str | None = None) -> None:
        self.name = name
        self.parent = parent
        self.help = help
        self.children: dict[str, Command | Group] = {}

    @property
    def root(self) -> AXI:
        node = self
        while node.parent is not None:
            node = node.parent
        assert isinstance(node, AXI)
        return node

    @property
    def full_name(self) -> str:
        if self.parent is None:
            return self.name
        return f"{self.parent.full_name} {self.name}"

    def _add(self, name: str, child: Command | Group) -> None:
        if not name or name.startswith("-") or " " in name:
            raise DefinitionError(f"invalid command name {name!r}")
        if name in self.children:
            raise DefinitionError(f"{self.full_name}: {name!r} is defined twice")
        self.children[name] = child

    def all_children(self) -> dict[str, Command | Group]:
        """Children as users see them (the root adds built-in commands)."""
        return self.children

    def group(self, name: str, *, help: str | None = None) -> Group:
        g = Group(name, self, help)
        self._add(name, g)
        return g

    @overload
    def command(self, fn: F, /) -> F: ...
    @overload
    def command(
        self,
        name: str | None = None,
        *,
        help: str | None = None,
        examples: Sequence[str] | None = None,
        response_format: str | None = None,
        default_fields: Sequence[str] | None = None,
        max_default_fields: int = MAX_DEFAULT_FIELDS,
        items_key: str | None = None,
        next_steps: Sequence[str] | None = None,
        empty: str | None = None,
    ) -> Callable[[F], F]: ...

    def command(self, name: Any = None, **options: Any) -> Any:
        """Register a command. Usable as ``@app.command`` or ``@app.command(...)``.

        ``next_steps`` are suggested follow-up commands shown with the output
        (``{bin}`` becomes the tool name); ``empty`` is the message shown when
        the command returns an empty list. Commands can add to both at run time
        with ``fastaxi.response``.
        """
        if callable(name):
            fn = name
            self._add(fn.__name__.replace("_", "-"), Command(fn, fn.__name__.replace("_", "-"), self))
            return fn

        def decorator(fn: F) -> F:
            cmd_name = name or fn.__name__.replace("_", "-")
            self._add(cmd_name, Command(fn, cmd_name, self, **options))
            return fn

        return decorator


class AXI(Group):
    """An Agent eXperience Interface CLI.

    ``response_format`` sets an app-wide output format ("toon" or "csv") that
    commands without their own ``response_format`` use; by default each
    command's format is inferred from its return type.

    ``skill`` replaces the generated Agent Skill text (a string or a ``Path``);
    ``{bin}``, ``{usage}`` and ``{commands}`` in it are filled in. See
    ``fastaxi.skill``. ``skill_description`` overrides just its description.
    """

    def __init__(
        self,
        name: str,
        *,
        description: str = "",
        version: str | None = None,
        dist: str | None = None,
        response_format: str | None = None,
        format_flag: bool = True,
        strict_docs: bool = False,
        builtins: bool = True,
        skill: str | Path | None = None,
        skill_description: str | None = None,
    ) -> None:
        super().__init__(name, None)
        if response_format is not None and response_format not in FORMATS:
            raise DefinitionError(f"response_format must be one of {FORMATS}, got {response_format!r}")
        self.description = description
        self.version = version
        self.dist = dist or name
        self.skill = skill
        self.skill_description = skill_description
        self.response_format = response_format
        self.format_flag = format_flag
        self.strict_docs = strict_docs
        self.home_command: Command | None = None
        self.builtins = builtins
        self._builtins: dict[str, Command | Group] | None = None
        self._prog: str = ""
        self._validated = False

    # -- registration -----------------------------------------------------

    @overload
    def home(self, fn: F, /) -> F: ...
    @overload
    def home(
        self,
        *,
        next_steps: Sequence[str] | None = None,
        empty: str | None = None,
        default_fields: Sequence[str] | None = None,
        max_default_fields: int = MAX_DEFAULT_FIELDS,
        items_key: str | None = None,
    ) -> Callable[[F], F]: ...

    def home(self, fn: Any = None, **options: Any) -> Any:
        """Register the content-first view shown when the tool runs with no arguments.

        Usable as ``@app.home`` or ``@app.home(next_steps=[...])``.
        """

        def register(fn: F) -> F:
            if self.home_command is not None:
                raise DefinitionError("home view is defined twice")
            cmd = Command(fn, "", self, is_home=True, **options)
            if any(s.required for s in cmd.params):
                raise DefinitionError("home view: parameters must all have defaults")
            self.home_command = cmd
            return fn

        return register(fn) if callable(fn) else register

    def all_children(self) -> dict[str, Command | Group]:
        if not self.builtins:
            return self.children
        if self._builtins is None:
            from .builtins import build

            self._builtins = build(self)
        return {**self.children, **{k: v for k, v in self._builtins.items() if k not in self.children}}

    def commands(self) -> list[Command]:
        out: list[Command] = [self.home_command] if self.home_command else []
        stack: list[Group] = [self]
        while stack:
            for child in stack.pop().all_children().values():
                if isinstance(child, Group):
                    stack.append(child)
                else:
                    out.append(child)
        return out

    def render_skill(self) -> str:
        """This tool's Agent Skill (``SKILL.md``) text, generated from its help."""
        from .skill import render_skill

        return render_skill(self)

    def tools(
        self,
        *,
        prefix: str | None = None,
        include: Sequence[str] | None = None,
        exclude: Sequence[str] | None = None,
        home: bool = True,
        errors: Literal["return", "raise"] = "return",
    ) -> list[Callable[..., Any]]:
        """Each command as a plain function, ready to hand to an agent framework.

        Tools are named ``<prefix>_<command>`` (prefix defaults to the app name).
        ``include``/``exclude`` take command paths such as ``"list"`` or
        ``"repo ls"``; ``home=False`` leaves out the home view. Tools return the
        CLI's text output; errors come back as text unless ``errors="raise"``.
        See ``fastaxi.tools``.
        """
        from .tools import build_tools

        return build_tools(
            self,
            prefix=prefix,
            include=list(include) if include else None,
            exclude=list(exclude) if exclude else None,
            home=home,
            errors=errors,
        )

    def check(self) -> tuple[list[str], list[str]]:
        """Check docstrings against signatures. Returns ``(errors, warnings)``."""
        from .docs import parse_docstring

        errors: list[str] = []
        warns: list[str] = []
        for cmd in self.commands():
            where = f"command {cmd.full_name!r}" if cmd.name else "home view"
            doc = parse_docstring(cmd.fn)
            names = {s.name for s in cmd.params if s.owner is None} | {s.owner for s in cmd.params if s.owner}
            for documented in doc.params:
                if documented not in names:
                    errors.append(f"{where}: docstring documents {documented!r}, which is not a parameter")
            for s in cmd.params:
                if s.owner is None and not s.info.help and s.name not in doc.params:
                    warns.append(f"{where}: parameter {s.name!r} has no help text")
        if self.skill is not None:
            from .skill import render_skill

            try:
                render_skill(self)
            except DefinitionError as exc:
                errors.append(f"skill: {exc}")
        return errors, warns

    def validate(self) -> None:
        """Raise ``DefinitionError`` for docstring drift; warn about undocumented parameters."""
        errors, warns = self.check()
        if self.strict_docs:
            errors, warns = errors + warns, []
        if errors:
            raise DefinitionError("; ".join(errors))
        for w in warns:
            warnings.warn(w, stacklevel=2)

    # -- running ----------------------------------------------------------

    def get_version(self) -> str:
        if self.version:
            return self.version
        from importlib.metadata import PackageNotFoundError, version

        try:
            return version(self.dist)
        except PackageNotFoundError:
            return "unknown"

    def exec_path(self) -> str:
        """Path of the executable this run was started from (for hooks)."""
        return self._prog

    def run(self, argv: Sequence[str] | None = None) -> NoReturn:
        """Entry point: run with ``sys.argv`` and exit."""
        try:
            code = self.main(argv, out=sys.stdout, err=sys.stderr)
            sys.stdout.flush()
        except BrokenPipeError:
            # The reader went away (e.g. `| head`): that is success, not a crash.
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
            code = 0
        except KeyboardInterrupt:
            code = 130
        sys.exit(code)

    def invoke(self, args: str | Sequence[str] = (), *, prog: str | None = None) -> Result:
        """Run in-process like a shell would and capture the output (for tests).

        The first call also runs ``validate()``, so docstring drift fails tests.
        """
        if not self._validated:
            self.validate()
            self._validated = True
        argv = shlex.split(args) if isinstance(args, str) else list(args)
        out, err = io.StringIO(), io.StringIO()
        code = self.main(argv, out=out, err=err, prog=self.name if prog is None else prog)
        return Result(out.getvalue(), err.getvalue(), code)

    def main(
        self,
        argv: Sequence[str] | None = None,
        *,
        out: IO[str],
        err: IO[str],
        prog: str | None = None,
    ) -> int:
        """Run once and return the exit code. Never raises for expected failures."""
        argv = list(sys.argv[1:] if argv is None else argv)
        prog = prog if prog is not None else (sys.argv[0] if sys.argv else self.name)
        self._prog = prog
        try:
            return self._dispatch(argv, out, err, prog)
        except BrokenPipeError:
            raise
        except AxiError as exc:
            _write(out, encode(exc.to_dict()))
            return exc.code
        except Exception as exc:  # noqa: BLE001 - the error boundary
            if os.environ.get("AXI_DEBUG"):
                traceback.print_exc(file=err)
            _write(out, encode({
                "error": f"internal error ({type(exc).__name__})",
                "hint": "rerun with AXI_DEBUG=1 to print a traceback to stderr",
            }))
            return 1

    def _dispatch(self, argv: list[str], out: IO[str], err: IO[str], prog: str) -> int:
        from .help import display_bin, group_help

        if not argv:
            if self.home_command is None:
                _write(out, group_help(self))
                return 0
            header = encode({"bin": display_bin(prog, self.name), "description": self.description})
            return self._execute(self.home_command, [], out, err, header=header)
        if len(argv) == 1 and argv[0] in VERSION_FLAGS:
            _write(out, self.get_version())
            return 0

        node: Group | Command = self
        rest = argv
        while isinstance(node, Group) and rest:
            tok = rest[0]
            if tok in ("--help", "-h"):
                _write(out, group_help(node))
                return 0
            if tok.startswith("-"):
                valid = ["--help", "--version"] if node is self else ["--help"]
                close = difflib.get_close_matches(tok, valid, n=1)
                raise UsageError(
                    f"unknown flag {tok}",
                    hint=f"did you mean {close[0]}?" if close else f"flags go after the command: {node.full_name} <command> [flags]",
                    flags=valid,
                )
            child = node.all_children().get(tok)
            if child is None:
                names = list(node.all_children())
                close = difflib.get_close_matches(tok, names, n=1)
                raise UsageError(
                    f"unknown command {tok}",
                    hint=f"did you mean {close[0]}?" if close else None,
                    commands=names,
                )
            node, rest = child, rest[1:]
        if isinstance(node, Group):
            _write(out, group_help(node))
            return 0
        return self._execute(node, rest, out, err)

    def _execute(
        self,
        cmd: Command,
        rest: list[str],
        out: IO[str],
        err: IO[str],
        *,
        header: str | None = None,
    ) -> int:
        values, ctl = parse_argv(rest, cmd.params, cmd.controls, cmd.usage())
        if ctl.help:
            from .help import command_help

            _write(out, command_help(cmd))
            return 0
        fmt = cmd.plan.format
        if ctl.format is not None:
            if ctl.format not in FORMATS:
                raise UsageError("invalid value for --format", hint=f"expected one of {', '.join(FORMATS)} (got {ctl.format})")
            fmt = ctl.format
        fields = cmd.plan.resolve_fields(ctl.fields)

        result, extras = cmd.invoke(values)

        full_command = shlex.join([self.name, *cmd.full_name.split()[1:], *rest, "--full"])
        rendered = render(
            result, cmd.plan, extras, fmt=fmt, fields=fields, full=ctl.full, full_command=full_command
        )
        body = rendered.stdout
        if header is not None:
            body = header + "\n" + body
        _write(out, body)
        if rendered.stderr:
            out.flush()  # keep CSV body before its metadata when streams are merged
            _write(err, rendered.stderr)
        return 0


def _write(stream: IO[str], text: str) -> None:
    stream.write(text if text.endswith("\n") else text + "\n")
