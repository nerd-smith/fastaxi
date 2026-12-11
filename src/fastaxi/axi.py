from __future__ import annotations

import asyncio
import contextlib
import inspect
import io
import os
import shlex
import sys
import traceback
import warnings
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import (
    IO,
    Any,
    NoReturn,
    TypeVar,
    cast,
    get_type_hints,
    overload,
)

from .depend import Scope
from .errors import AxiError, DefinitionError, UsageError, did_you_mean
from .help import command_help, display_bin, group_help, parse_docstring
from .output import FORMATS, MAX_DEFAULT_FIELDS, OutputPlan, build_plan
from .params import DepSpec, ParamSpec, build_params
from .parsing import DEFAULT_PAGE_SIZE, Controls, ControlSet, parse_argv
from .rendering import Rendered, encode, render
from .response import Extras, data_annotation, split_result
from .tools import build_tool

VERSION_FLAGS = ("--version", "-v", "-V")

CommandFn = TypeVar("CommandFn", bound=Callable[..., Any])


@dataclass
class Result:
    """What ``AXI.invoke`` captured from one run.

    Attributes:
        stdout: Everything the run wrote to standard output.
        stderr: Everything the run wrote to standard error.
        exit_code: The exit code the run returned.
    """

    stdout: str
    stderr: str
    exit_code: int


class Command:
    """A registered command: its function, parsed parameters and output plan.

    Built by ``Group.command`` and ``AXI.home``, which pass their options
    through (see ``Group.command``); ``is_home`` marks the home view. Definition
    problems raise ``DefinitionError`` here, at registration time.
    """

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
        next_steps: Sequence[str] | None = None,
        empty: str | None = None,
        paginate: bool = False,
        is_home: bool = False,
    ) -> None:
        """Build a command from *fn* and validate its definition.

        Args:
            fn: The function to call when the command runs.
            name: The command name as typed after the app name; ``""`` for
                the home view.
            parent: The group the command is registered on.
            help: One-line summary, overriding the docstring.
            examples: Example invocations shown in ``--help``.
            response_format: Output format for this command; defaults to the
                app-wide format.
            default_fields: Fields ``--fields`` shows when not requested;
                inferred from the record type when omitted.
            max_default_fields: Cap on how many fields are shown by default.
            next_steps: Follow-up commands suggested with the output;
                ``{bin}`` becomes the tool name.
            empty: Message shown when the command returns an empty list.
            paginate: Whether the command offers ``--limit`` and ``--offset``.
                The framework pages the returned list and suggests the next
                page, unless the function declares ``limit`` and ``offset``
                parameters itself, in which case it pages them.
            is_home: Whether this is the home view, run with no arguments.

        Raises:
            DefinitionError: If the return type cannot be resolved, or a
                parameter claims a flag fastaxi reserves.
        """
        self.fn = fn
        self.name = name
        self.parent = parent
        self.help = help
        self.examples = list(examples or [])
        self.next_steps = list(next_steps or [])
        self.empty = empty
        where = self.where
        self.params: list[ParamSpec]
        self.dependencies: list[DepSpec]
        self.params, self.dependencies = build_params(fn, where)
        try:
            return_type = get_type_hints(fn, include_extras=True).get(
                "return",
                inspect.Signature.empty,
            )
            # `-> tuple[list[Todo], Response]` is planned as `list[Todo]`
            return_type = data_annotation(return_type)
        except NameError as exc:
            raise DefinitionError(
                f"{where}: cannot resolve return type ({exc})",
            ) from exc
        root = parent.root
        self.plan: OutputPlan = build_plan(
            return_type,
            where=where,
            response_format=response_format,
            app_format=root.response_format,
            default_fields=list(default_fields) if default_fields else None,
            max_default_fields=max_default_fields,
            is_home=is_home,
        )
        declared = {"limit", "offset"} & {spec.name for spec in self.params}
        if paginate and declared and declared != {"limit", "offset"}:
            raise DefinitionError(
                f"{where}: paginate=True needs both 'limit' and 'offset' "
                "parameters, or neither",
            )
        # A command that declares both parameters pages them itself; the
        # framework only reserves the flags when the command does not.
        self.pages_itself = paginate and declared == {"limit", "offset"}
        self.controls = ControlSet(
            fields=self.plan.supports_fields,
            format=root.format_flag and self.plan.csv_ok and not is_home,
            full=bool(self.plan.truncate),
            paginate=paginate and not self.pages_itself,
        )
        taken = {spec.flag for spec in self.params} | {
            alias for spec in self.params for alias in spec.aliases
        }
        clash = taken & set(self.controls.flags())
        if clash:
            raise DefinitionError(
                f"{where}: {', '.join(sorted(clash))} is reserved by fastaxi",
            )

    @property
    def full_name(self) -> str:
        """How it is typed, with the app name.

        Returns:
            The command as typed on the command line, e.g. ``"todo-axi list"``.
        """
        return " ".join(
            part for part in (self.parent.full_name, self.name) if part
        )

    @property
    def path(self) -> str:
        """How it is typed after the app name.

        Returns:
            The path without the app name, e.g. ``"list"`` or ``"repo ls"``;
            ``""`` for the home view.
        """
        return " ".join(part for part in (self.parent.path, self.name) if part)

    @property
    def where(self) -> str:
        """How definition errors name this command.

        Returns:
            A label for error messages, e.g. ``"command 'todo-axi list'"`` or
            ``"home view"``.
        """
        return f"command {self.full_name!r}" if self.name else "home view"

    @property
    def summary(self) -> str:
        """One-line description of the command.

        Returns:
            ``help=`` if given, else the summary line of the function's
            docstring.
        """
        return self.help or parse_docstring(self.fn).summary

    def usage(self) -> str:
        """Build the ``usage:`` line for help output.

        Returns:
            The usage string, e.g. ``"todo-axi view <id> [flags]"``.
        """
        parts = [self.full_name]
        for spec in self.params:
            if spec.kind == "arg":
                token = spec.display + ("..." if spec.is_list else "")
                parts.append(token if spec.required else f"[{token}]")
            elif spec.required:
                parts.append(f"{spec.flag} {spec.placeholder()}".strip())
        if (
            any(
                spec.kind == "flag" and not spec.required
                for spec in self.params
            )
            or self.controls.flags()
        ):
            parts.append("[flags]")
        return " ".join(parts)

    # -- running (shared by the CLI and by tools) --------------------------

    def _new_extras(self) -> Extras:
        """Build the static extras for a new run.

        Returns:
            An ``Extras`` seeded with the decorator's ``next_steps`` and
            ``empty``, which the command can add to while it runs.
        """
        return Extras(
            default_next_steps=list(self.next_steps),
            empty=self.empty,
        )

    def _finish_extras(self, extras: Extras) -> Extras:
        """Fill in ``{bin}`` placeholders in a finished set of extras.

        Args:
            extras: The extras collected during the run.

        Returns:
            The same ``Extras`` with every ``{bin}`` replaced by the tool
            name.
        """
        fill = self.parent.root.fill_bin
        extras.next_steps = [fill(step) for step in extras.next_steps]
        extras.default_next_steps = [
            fill(step) for step in extras.default_next_steps
        ]
        if extras.empty is not None:
            extras.empty = fill(extras.empty)
        return extras

    def invoke(self, values: dict[str, Any]) -> tuple[Any, Extras]:
        """Call the command synchronously.

        Args:
            values: Parsed parameter values to pass to the command function.

        Returns:
            The command's data and its extras (next steps, empty message,
            totals, summaries).
        """
        if self.dependencies:
            return asyncio.run(self._arun(values))
        result = self.fn(**values)
        if inspect.iscoroutine(result):
            result = asyncio.run(result)
        return self._split(result)

    async def ainvoke(self, values: dict[str, Any]) -> tuple[Any, Extras]:
        """Call the command for callers already inside an event loop.

        Args:
            values: Parsed parameter values to pass to the command function.

        Returns:
            The command's data and its extras.
        """
        if self.dependencies:
            return await self._arun(values)
        result = self.fn(**values)
        if inspect.iscoroutine(result):
            result = await result
        return self._split(result)

    async def _arun(
        self,
        values: dict[str, Any],
    ) -> tuple[Any, Extras]:
        """Resolve dependencies, call the command, and tear down.

        Args:
            values: Parsed parameter values to pass to the command function.

        Returns:
            The command's data and its extras.
        """
        stack: contextlib.AsyncExitStack = contextlib.AsyncExitStack()
        scope = Scope(self.parent.root, stack)
        try:
            dep_values = await scope.aresolve(self.dependencies)
            all_values = {**values, **dep_values}
            result = self.fn(**all_values)
            if inspect.iscoroutine(result):
                data = await result
                return self._split(data)
            return self._split(result)
        finally:
            await stack.aclose()

    def _split(self, result: object) -> tuple[Any, Extras]:
        """Separate the data from an optional ``Response`` and merge extras.

        Args:
            result: Whatever the command function returned; may be plain
                data or ``(data, Response)``.

        Returns:
            The data and the merged extras.
        """
        data, response = split_result(result)
        extras = self._new_extras()
        if response is not None:
            extras.apply(response)
        return data, self._finish_extras(extras)

    def render(
        self,
        result: object,
        extras: Extras,
        *,
        output_format: str | None = None,
        fields: list[str] | None,
        full: bool,
        full_command: str,
    ) -> Rendered:
        """Render a result from ``invoke`` into output text.

        Args:
            result: The data returned by the command.
            extras: The extras merged during the run.
            output_format: Format to render in; defaults to the command's
                planned format.
            fields: Fields to include, or ``None`` for the plan's defaults.
            full: Whether to skip truncation.
            full_command: The command to suggest for untruncated output.

        Returns:
            The rendered stdout and stderr text.
        """
        return render(
            result,
            self.plan,
            extras,
            output_format=output_format or self.plan.format,
            fields=fields,
            full=full,
            full_command=full_command,
        )


class Group:
    """A named set of subcommands, such as ``repo`` in ``tool repo ls``. Create one with ``group()``."""

    def __init__(
        self,
        name: str,
        parent: Group | None,
        help: str | None = None,
    ) -> None:
        """Create a group.

        Args:
            name: The name as typed, e.g. ``"repo"``.
            parent: The enclosing group, or ``None`` for the app itself.
            help: One-line description for ``--help`` listings.
        """
        self.name = name
        self.parent = parent
        self.help = help
        self.children: dict[str, Command | Group] = {}

    @property
    def root(self) -> AXI:
        """The ``AXI`` this group belongs to.

        Returns:
            The top-level ``AXI`` app reached by walking up the parents.
        """
        node = self
        while node.parent is not None:
            node = node.parent
        assert isinstance(node, AXI)
        return node

    @property
    def full_name(self) -> str:
        """How the group is typed, with the app name.

        Returns:
            The group as typed on the command line, e.g. ``"todo-axi repo"``.
        """
        if self.parent is None:
            return self.name
        return f"{self.parent.full_name} {self.name}"

    @property
    def path(self) -> str:
        """How the group is typed after the app name.

        Returns:
            The path without the app name, e.g. ``"repo"``; ``""`` for the
            app itself.
        """
        if self.parent is None:
            return ""
        return " ".join(part for part in (self.parent.path, self.name) if part)

    @property
    def summary(self) -> str:
        """One-line description for ``--help`` listings.

        Returns:
            The ``help=`` text, or ``""`` if none was given.
        """
        return self.help or ""

    def _add(self, name: str, child: Command | Group) -> None:
        """Register a child under this group.

        Args:
            name: The child's name as typed.
            child: The ``Command`` or ``Group`` to register.

        Raises:
            DefinitionError: If the name is empty, starts with ``-``, contains
                a space, or is already defined.
        """
        if not name or name.startswith("-") or " " in name:
            raise DefinitionError(f"invalid command name {name!r}")
        if name in self.children:
            raise DefinitionError(
                f"{self.full_name}: {name!r} is defined twice",
            )
        self.children[name] = child

    def all_children(self) -> dict[str, Command | Group]:
        """Children as users see them.

        Returns:
            The registered commands and subgroups; the root app adds its
            built-in commands.
        """
        return self.children

    def group(self, name: str, *, help: str | None = None) -> Group:
        """Add a subgroup and return it.

        Args:
            name: The group's name as typed.
            help: One-line description for ``--help`` listings.

        Returns:
            The new subgroup; register commands on it with ``.command``.
        """
        subgroup = Group(name, self, help)
        self._add(name, subgroup)
        return subgroup

    @overload
    def command(self, fn: CommandFn, /) -> CommandFn: ...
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
        next_steps: Sequence[str] | None = None,
        empty: str | None = None,
        paginate: bool = False,
    ) -> Callable[[CommandFn], CommandFn]: ...

    def command(
        self,
        name: Any = None,
        *,
        help: str | None = None,
        examples: Sequence[str] | None = None,
        response_format: str | None = None,
        default_fields: Sequence[str] | None = None,
        max_default_fields: int = MAX_DEFAULT_FIELDS,
        next_steps: Sequence[str] | None = None,
        empty: str | None = None,
        paginate: bool = False,
    ) -> Any:
        """Register a command.

        Usable bare as ``@app.command`` or with options as
        ``@app.command(...)``.

        Args:
            name: The command name as typed; defaults to the function name
                with underscores replaced by hyphens.
            help: One-line summary, overriding the docstring.
            examples: Example invocations shown in ``--help``.
            response_format: Output format for this command; defaults to the
                app-wide format.
            default_fields: Fields ``--fields`` shows when not requested.
            max_default_fields: Cap on how many fields are shown by default.
            next_steps: Follow-up commands suggested with the output;
                ``{bin}`` becomes the tool name.
            empty: Message shown when the command returns an empty list.
            paginate: Whether the command offers ``--limit`` and ``--offset``.
                The framework pages the returned list and suggests the next
                page, unless the function declares ``limit`` and ``offset``
                parameters itself, in which case it pages them.

        Returns:
            The decorated function unchanged. A command can replace
            ``next_steps`` and ``empty``, and set a total and summary, by
            returning ``data, Response(...)``.

        Raises:
            DefinitionError: If the name is invalid or already defined.
        """
        if callable(name):
            fn = name
            self._add(
                fn.__name__.replace("_", "-"),
                Command(fn, fn.__name__.replace("_", "-"), self),
            )
            return fn

        def decorator(fn: CommandFn) -> CommandFn:
            cmd_name = name or fn.__name__.replace("_", "-")
            self._add(
                cmd_name,
                Command(
                    fn,
                    cmd_name,
                    self,
                    help=help,
                    examples=examples,
                    response_format=response_format,
                    default_fields=default_fields,
                    max_default_fields=max_default_fields,
                    next_steps=next_steps,
                    empty=empty,
                    paginate=paginate,
                ),
            )
            return fn

        return decorator


class AXI(Group):
    """An Agent eXperience Interface CLI.

    ``response_format`` sets an app-wide output format ("toon" or "csv") that
    commands without their own ``response_format`` use; by default each
    command's format is inferred from its return type.

    ``skill`` replaces the generated Agent Skill text (a string or a ``Path``);
    ``{bin}``, ``{usage}`` and ``{commands}`` in it are filled in. See
    ``fastaxi.setup.skill``. ``skill_description`` overrides just its
    description.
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
        """Create an app.

        Args:
            name: The tool name as typed on the command line.
            description: One-line description shown in help and the skill.
            version: Version to report for ``--version``; defaults to the
                installed version of ``dist``.
            dist: The installed distribution to read the version from;
                defaults to ``name``.
            response_format: App-wide output format ("toon" or "csv") that
                commands without their own format use.
            format_flag: Whether to offer the ``--format`` flag.
            strict_docs: Whether a parameter with no help text (neither
                ``Info(help=...)`` nor an ``Args:`` entry) makes
                ``validate()`` fail with ``DefinitionError`` instead of
                only warning.
            builtins: Whether the app also gets the built-in ``setup``
                group (hooks, skill, status, uninstall) for connecting
                coding agents; a ``setup`` you register yourself takes
                precedence.
            skill: Replacement Agent Skill text (a string or a ``Path``);
                ``{bin}``, ``{usage}`` and ``{commands}`` in it are filled
                in. See ``fastaxi.setup.skill``.
            skill_description: Override just the skill's description.

        Raises:
            DefinitionError: If ``response_format`` is not a known format.
        """
        super().__init__(name, None)
        if response_format is not None and response_format not in FORMATS:
            raise DefinitionError(
                f"response_format must be one of {FORMATS}, got {response_format!r}",
            )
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
        self._providers: dict[type, Callable[..., Any]] = {}
        self.dependency_overrides: dict[Any, Callable[..., Any]] = {}

    def provide(
        self,
        key: type,
        factory: Callable[..., Any] | None = None,
    ) -> Callable[..., Any]:
        """Register a provider keyed by *key* (the resolved annotation).

        Args:
            key: The type ``Depends()`` should resolve to.
            factory: The callable that produces the value; omit it to use
                this method as a decorator.

        Returns:
            The factory when given directly, else a decorator, so that
            ``Depends()`` can resolve by type without an explicit callable.
        """
        if factory is not None:
            self._providers[key] = factory
            return factory

        def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
            self._providers[key] = fn
            return fn

        return decorator

    # -- registration -----------------------------------------------------

    @overload
    def home(self, fn: CommandFn, /) -> CommandFn: ...
    @overload
    def home(
        self,
        *,
        next_steps: Sequence[str] | None = None,
        empty: str | None = None,
        default_fields: Sequence[str] | None = None,
        max_default_fields: int = MAX_DEFAULT_FIELDS,
    ) -> Callable[[CommandFn], CommandFn]: ...

    def home(
        self,
        fn: Any = None,
        *,
        next_steps: Sequence[str] | None = None,
        empty: str | None = None,
        default_fields: Sequence[str] | None = None,
        max_default_fields: int = MAX_DEFAULT_FIELDS,
    ) -> Any:
        """Register the content-first view shown when the tool runs with no
        arguments.

        Usable bare as ``@app.home`` or with options as
        ``@app.home(next_steps=[...])``.

        Args:
            fn: The function to call for the home view.
            next_steps: Follow-up commands suggested with the output;
                ``{bin}`` becomes the tool name.
            empty: Message shown when the command returns an empty list.
            default_fields: Fields ``--fields`` shows when not requested.
            max_default_fields: Cap on how many fields are shown by default.

        Returns:
            The decorated function unchanged.

        Raises:
            DefinitionError: If the home view is defined twice, or any of its
                parameters lack defaults.
        """

        def register(fn: CommandFn) -> CommandFn:
            if self.home_command is not None:
                raise DefinitionError("home view is defined twice")
            cmd = Command(
                fn,
                "",
                self,
                is_home=True,
                next_steps=next_steps,
                empty=empty,
                default_fields=default_fields,
                max_default_fields=max_default_fields,
            )
            if any(spec.required for spec in cmd.params):
                raise DefinitionError(
                    "home view: parameters must all have defaults",
                )
            self.home_command = cmd
            return fn

        return register(fn) if callable(fn) else register

    def all_children(self) -> dict[str, Command | Group]:
        """Children as users see them.

        Returns:
            The app's commands plus the built-ins (``setup``) it does not
            override.
        """
        if not self.builtins:
            return self.children
        if self._builtins is None:
            from .setup import build

            self._builtins = build(self)
        return {
            **self.children,
            **{
                name: child
                for name, child in self._builtins.items()
                if name not in self.children
            },
        }

    def commands(self, *, builtins: bool = True) -> list[Command]:
        """Every command in ``--help`` order, home view first.

        Args:
            builtins: Whether to include the built-in ``setup`` commands.

        Returns:
            All commands, home view first when defined.
        """

        def walk(group: Group) -> Iterator[Command]:
            for child in (
                group.all_children() if builtins else group.children
            ).values():
                if isinstance(child, Group):
                    yield from walk(child)
                else:
                    yield child

        return ([self.home_command] if self.home_command else []) + list(
            walk(self),
        )

    def fill_bin(self, text: str) -> str:
        """Replace ``{bin}`` placeholders with the tool name.

        Args:
            text: The text to fill in.

        Returns:
            The text with every ``{bin}`` replaced by the tool name.
        """
        return text.replace("{bin}", self.name)

    def render_skill(self) -> str:
        """Render this tool's Agent Skill.

        Returns:
            The ``SKILL.md`` text, generated from the tool's help.
        """
        from .setup.skill import render_skill

        return render_skill(self)

    def tool(self) -> Callable[[str], str]:
        """This tool's CLI as one plain function, ready to hand to an agent
        framework.

        The function takes the command line as a single string — the same
        arguments, flags and errors a shell would pass — and returns the CLI's
        text output. An empty string runs the app's overview.

        Returns:
            One callable named after the app; see ``fastaxi.tools``.
        """
        return build_tool(self)

    def check(self) -> tuple[list[str], list[str]]:
        """Check docstrings against signatures.

        Returns:
            ``(errors, warnings)``: errors are docstring drift or missing
            dependency providers; warnings are undocumented parameters.
        """
        errors: list[str] = []
        warns: list[str] = []
        for cmd in self.commands():
            where = cmd.where
            docstring = parse_docstring(cmd.fn)
            all_names = (
                {spec.name for spec in cmd.params if spec.owner is None}
                | {spec.owner for spec in cmd.params if spec.owner}
                | {dep.name for dep in cmd.dependencies}
            )
            for documented in docstring.params:
                if documented not in all_names:
                    errors.append(
                        f"{where}: docstring documents {documented!r}, which is not a parameter",
                    )
            for spec in cmd.params:
                if (
                    spec.owner is None
                    and not spec.info.help
                    and spec.name not in docstring.params
                ):
                    warns.append(
                        f"{where}: parameter {spec.name!r} has no help text",
                    )
        # Validate that injected parameters have resolvable providers.
        for cmd in self.commands():
            if cmd.dependencies:
                for dep in cmd.dependencies:
                    dep_fn = dep.injection.dependency
                    if dep_fn and dep_fn in self.dependency_overrides:
                        continue  # override will be applied at runtime
                    if dep_fn:
                        continue  # explicit callable provided
                    if dep.annotation in self._providers:
                        continue  # type-based provider exists
                    if dep.annotation in self.dependency_overrides:
                        continue  # type-based override exists
                    errors.append(
                        f"{cmd.where}: {dep.name!r}: no provider for "
                        f"{dep.annotation.__name__}; use Depends(getter) or "
                        f"app.provide({dep.annotation.__name__})",
                    )

        if self.skill is not None:
            from .setup.skill import render_skill

            try:
                render_skill(self)
            except DefinitionError as exc:
                errors.append(f"skill: {exc}")
        return errors, warns

    def validate(self) -> None:
        """Validate the app's definitions.

        Raises:
            DefinitionError: For docstring drift; with ``strict_docs``, also
                for undocumented parameters.
        """
        errors, warns = self.check()
        if self.strict_docs:
            errors, warns = errors + warns, []
        if errors:
            raise DefinitionError("; ".join(errors))
        for warning in warns:
            warnings.warn(warning, stacklevel=2)

    # -- running ----------------------------------------------------------

    def get_version(self) -> str:
        """Determine the version to report.

        Returns:
            ``version=`` if given, else the installed version of ``dist``,
            else ``"unknown"``.
        """
        if self.version:
            return self.version
        from importlib.metadata import PackageNotFoundError, version

        try:
            return version(self.dist)
        except PackageNotFoundError:
            return "unknown"

    def exec_path(self) -> str:
        """Path of the executable this run was started from.

        Returns:
            The program path recorded by the current run, for hooks.
        """
        return self._prog

    def run(self, argv: Sequence[str] | None = None) -> NoReturn:
        """Entry point: run with ``sys.argv`` and exit.

        Args:
            argv: The arguments to run with; defaults to ``sys.argv[1:]``.
        """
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

    def invoke(
        self,
        args: str | Sequence[str] = (),
        *,
        prog: str | None = None,
    ) -> Result:
        """Run in-process like a shell would and capture the output (for tests).

        Args:
            args: The arguments as a string or a sequence.
            prog: The program name to record; defaults to the app name.

        Returns:
            The captured ``Result``. The first call also runs ``validate()``,
            so docstring drift fails tests.
        """
        if not self._validated:
            self.validate()
            self._validated = True
        argv = shlex.split(args) if isinstance(args, str) else list(args)
        stdout, stderr = io.StringIO(), io.StringIO()
        code = self.main(
            argv,
            out=stdout,
            err=stderr,
            prog=self.name if prog is None else prog,
        )
        return Result(stdout.getvalue(), stderr.getvalue(), code)

    def main(
        self,
        argv: Sequence[str] | None = None,
        *,
        out: IO[str],
        err: IO[str],
        prog: str | None = None,
    ) -> int:
        """Run once and return the exit code.

        Args:
            argv: The arguments to run with; defaults to ``sys.argv[1:]``.
            out: The stream to write output to.
            err: The stream to write errors to.
            prog: The program name to record; defaults to ``sys.argv[0]``.

        Returns:
            The exit code. Never raises for expected failures.
        """
        argv = list(sys.argv[1:] if argv is None else argv)
        prog = (
            prog
            if prog is not None
            else (sys.argv[0] if sys.argv else self.name)
        )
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
            _write(
                out,
                encode(
                    {
                        "error": f"internal error ({type(exc).__name__})",
                        "hint": "rerun with AXI_DEBUG=1 to print a traceback to stderr",
                    },
                ),
            )
            return 1

    def _dispatch(
        self,
        argv: list[str],
        stdout: IO[str],
        stderr: IO[str],
        program: str,
    ) -> int:
        """Walk the command tree and execute what the arguments select.

        Args:
            argv: The arguments after the program name.
            stdout: The stream to write output to.
            stderr: The stream to write errors to.
            program: The program name as invoked.

        Returns:
            The exit code.

        Raises:
            UsageError: For unknown flags or commands.
        """
        if not argv:
            if self.home_command is None:
                _write(stdout, group_help(self))
                return 0
            header = encode(
                {
                    "bin": display_bin(program, self.name),
                    "description": self.description,
                },
            )
            return self._execute(
                self.home_command,
                [],
                stdout,
                stderr,
                header=header,
            )
        if len(argv) == 1 and argv[0] in VERSION_FLAGS:
            _write(stdout, self.get_version())
            return 0

        node: Group | Command = self
        remaining = argv
        while isinstance(node, Group) and remaining:
            token = remaining[0]
            if token in ("--help", "-h"):
                _write(stdout, group_help(node))
                return 0
            if token.startswith("-"):
                valid = ["--help", "--version"] if node is self else ["--help"]
                raise UsageError(
                    f"unknown flag {token}",
                    hint=did_you_mean(token, valid)
                    or f"flags go after the command: {node.full_name} <command> [flags]",
                    flags=valid,
                )
            child = node.all_children().get(token)
            if child is None:
                names = list(node.all_children())
                raise UsageError(
                    f"unknown command {token}",
                    hint=did_you_mean(token, names),
                    commands=names,
                )
            node, remaining = child, remaining[1:]
        if isinstance(node, Group):
            _write(stdout, group_help(node))
            return 0
        return self._execute(node, remaining, stdout, stderr)

    def _execute(
        self,
        cmd: Command,
        remaining: list[str],
        stdout: IO[str],
        stderr: IO[str],
        *,
        header: str | None = None,
    ) -> int:
        """Parse arguments for *cmd*, run it, and write the rendered output.

        Args:
            cmd: The command to execute.
            remaining: The arguments after the command name.
            stdout: The stream to write output to.
            stderr: The stream to write errors to.
            header: Optional text to prepend to the output (used by the home
                view).

        Returns:
            The exit code.

        Raises:
            UsageError: For invalid flag values.
        """
        values, controls = parse_argv(
            remaining,
            cmd.params,
            cmd.controls,
            cmd.usage(),
        )
        if controls.help:
            _write(stdout, command_help(cmd))
            return 0
        output_format = cmd.plan.format
        if controls.format is not None:
            if controls.format not in FORMATS:
                raise UsageError(
                    "invalid value for --format",
                    hint=f"expected one of {', '.join(FORMATS)} (got {controls.format})",
                )
            output_format = controls.format
        fields = cmd.plan.resolve_fields(controls.fields)

        result, extras = cmd.invoke(values)

        if cmd.controls.paginate and not cmd.pages_itself:
            result, extras = _page_result(cmd, result, extras, controls)

        full_command = shlex.join(
            [self.name, *cmd.path.split(), *remaining, "--full"],
        )
        rendered = cmd.render(
            result,
            extras,
            output_format=output_format,
            fields=fields,
            full=controls.full,
            full_command=full_command,
        )
        body = rendered.stdout
        if header is not None:
            body = header + "\n" + body
        _write(stdout, body)
        if rendered.stderr:
            stdout.flush()  # keep CSV body before its metadata when streams are merged
            _write(stderr, rendered.stderr)
        return 0


def _page_result(
    cmd: Command,
    result: object,
    extras: Extras,
    controls: Controls,
) -> tuple[object, Extras]:
    """Slice a paginated command's list result and record the next page.

    Args:
        cmd: The command that ran.
        result: The command's data; only lists are paged, anything else
            passes through untouched.
        extras: The extras collected during the run.
        controls: The parsed control flags, with ``limit``/``offset``.

    Returns:
        The page to render, with ``total`` and a next-page suggestion set.
    """
    if not isinstance(result, (list, tuple)):
        return result, extras
    items = list(cast("Sequence[object]", result))
    offset = controls.offset or 0
    limit = controls.limit if controls.limit is not None else DEFAULT_PAGE_SIZE
    shown = items[offset : offset + limit]
    extras.total = len(items)
    if offset + len(shown) < len(items):
        step = f"{shlex.join([cmd.parent.root.name, *cmd.path.split()])} --offset {offset + limit}"
        extras.next_steps.insert(0, step)
    return shown, extras


def _write(stream: IO[str], text: str) -> None:
    """Write *text* to *stream*, ensuring it ends with a newline.

    Args:
        stream: The stream to write to.
        text: The text to write.
    """
    stream.write(text if text.endswith("\n") else text + "\n")
