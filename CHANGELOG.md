# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0] — 2026-12-10

### Added

- **Built-in pagination** - ``@app.command(paginate=True)`` adds ``--limit`` (default 50) and ``--offset`` (default 0) to a list command. fastaxi slices the returned list, reports an exact ``count: N of M total``, and suggests the next page (``help[n]: <cmd> --offset N``) when more items remain. A command that declares ``limit`` and ``offset`` parameters itself pages at the source instead: fastaxi passes the values in and leaves slicing to it. Declaring only one of the two is a ``DefinitionError``.

- **Dependency injection** — ``Depends()``, ``app.provide()``, and ``dependency_overrides``. Parameters marked with ``Annotated[T, Depends(factory)]`` or defaulting to ``Depends(factory)`` are resolved from callable factories instead of CLI arguments. Supports recursive sub-dependencies, per-invocation caching (``use_cache=True``), fresh instances (``use_cache=False``), yield-based teardown via generator dependencies, and override by callable identity or type for testing. Providers can also be registered globally via ``app.provide(Type)(factory)`` and resolved with bare ``Depends()`` that matches by type. See [Dependency Injection](dependencies.md).

### Examples & documentation

- **Todo AXI example demonstrates DI** — the home view's clock is now injected via ``Annotated[date, Depends(get_today)]`` instead of calling ``store.today()``, and the example's tests pass ``today`` straight to ``home()`` instead of monkeypatching.
- **Testing docs lead with direct function calls** — ``docs/testing.md`` now teaches importing a command and calling it, asserting on the data it returns, its ``Response`` extras, and the ``AxiError`` or ``ValidationError`` it raises. ``app.invoke()`` is kept as a short secondary section for checking the CLI surface (flags, ``--help``, exit codes), and ``app.check()`` covers docstring drift. The example's tests were rewritten the same way: ``examples/todo_axi/tests/test_todo_axi.py`` calls ``home()``, ``list_todos()``, ``view()``, ``add()`` and ``close()`` directly, with an autouse fixture resetting the store.
- **uv workspace** — ``examples/todo_axi`` is now a workspace member of the root project (``[tool.uv.workspace]``), resolved from the local checkout via ``tool.uv.sources``. Its standalone ``uv.lock`` is gone; run ``uv`` commands from the example directory as before and they use the root lockfile. The fastaxi version is bumped to ``0.3.0`` to match the DI release this example targets.

### Changed

- **Agent-framework tools are now a single function** — ``app.tools()`` (one function per
  command, with ``tool_spec``, ``ToolSpec`` and ``AxiToolError``) is replaced by ``app.tool()``,
  which returns one function that acts like the CLI: it takes the command line as a single
  string, parses it exactly like the shell would, and returns the CLI's text output. An empty
  string runs the overview; errors come back as text.
- **Removed the ``items_key`` command option** — ``@app.command(items_key=...)`` and ``@app.home(items_key=...)`` are gone. The key list output appears under is now always derived from the return annotation: a plural snake_case of the record type (``list[Todo]`` → ``todos``), falling back to ``items`` for lists without a record type.


## [0.2.0] — 2026-12-02

### Changed

#### Core framework
- **Runtime dependency declarations** — added explicit `[project.dependencies]` section listing all transitive packages required at import time: `pydantic`, `toon-format`, `griffe`, and `typing-extensions`. Previously only dev-dependencies were declared, which meant installs via `pip install fastaxi` could fail when those packages weren't present.

### Examples & documentation

- **Todo AXI example is now fully self-contained** — `examples/todo_axi/` now ships its own `pyproject.toml`, `uv.lock`, `SKILL.md`, and `README.md`. It no longer depends on the parent workspace's editable graph. Run it from anywhere:
  ```bash
  cd examples/todo_axi
  uv sync   # installs fastaxi + all dependencies
  uv run python -m todo_axi list
  ```
- **Source moved to `src/` layout** — the package code lives under `examples/todo_axi/src/todo_axi/`, following standard Python packaging conventions. This also fixes wheel building issues that occurred with the flat layout.
- **Tests migrated into the example** — end-to-end tests live at `examples/todo_axi/tests/test_todo_axi.py` alongside the source, so they can be run independently without the parent workspace.
- **README updated** — comprehensive quick-start guide showing every command with real output, plus side-by-side comparison of CSV vs TOON output formats.
- **SKILL.md relocated** — moved from `examples/skills/todo-axi/SKILL.md` into `examples/todo_axi/SKILL.md` where it lives next to the rendered skill source.
- Removed shared `examples/pyproject.toml` and `examples/uv.lock` since the single example now stands alone.


## [0.1.0] — 2025-11-28

### Added

#### Core framework
- `AXI` class — the primary builder for AXI-compliant CLIs from typed Python functions and Pydantic models.
- `Command` / `Group` types — represent individual commands and command groupings within an application tree.
- `Result` dataclass — captures command execution results (return value, exit code, stdout/stderr).
- Automatic argument parsing from function signatures and Pydantic model fields.
- Support for scalar types: `str`, `int`, `float`, `bool`, `Decimal`, `date`, `datetime`, `time`, `timedelta`, `UUID`, `Path`.
- Enum support via Pydantic `EnumTypeHandler`.
- Custom type annotation (`CustomAnnotation`) for integrating arbitrary Pydantic validators and field constraints.
- Literal types with TOON rendering when only one variant exists.

#### Markers & annotations
- `Default` marker — marks a field for inclusion in compact/default output modes.
- `Flag` marker — creates a CLI flag from a boolean-typed parameter.
- `Arg` marker — adds metadata (e.g. hidden flags) to parameters.
- `Truncate` marker — sets per-field truncation limits for verbose mode.
- `Hidden` alias — shorthand for `Arg(hidden=True)`.
- `Response` dataclass — wraps structured return values with optional extras like error info and next steps.
- `data_annotation` helper — attaches response extras as a type hint.

#### Error handling
- `AxiError` base exception — expected failures rendered on stdout with exit code 1 by default. Includes `message`, `hint`, `help` (actionable suggestions), and arbitrary extra keys. Supports custom exit codes.
- `DefinitionError` — raised during AXI construction when command definitions are invalid (missing docstrings, type mismatches, missing required args, etc.).
- `UsageError` — raised at parse time for malformed CLI usage; includes self-healing help messages.
- `did_you_mean` utility — fuzzy-matches misspelled flags or subcommands.

#### Output & rendering
- Multi-format output: **TOON** (default, agent-friendly table-of-named-values), **CSV**, **JSON**, **Markdown**.
- Three output levels: **compact** (defaults-only columns), **fields** (user-selected columns via `--fields`), **verbose** (all fields).
- Auto-escapes values containing whitespace or delimiters.
- Built-in totals display (`count: N of M total`).
- Next-step hints injected into output (e.g. `help[1]: fastaxi list --status open`).
- Empty-state guidance returned when queries produce no results.
- Consistent formatting across all output paths with deterministic key ordering.

#### Help system
- Docstring parser — extracts summary, description, and per-parameter help text from Google-style docstrings using the `griffe` library.
- `--help` / `-h` — displays formatted command-level help with section headers (Description, Args, Examples, Hidden).
- `--version` / `-v` / `-V` — prints `<name>: <version>` via package metadata.
- Group-level help lists available subcommands.
- Binary display shows the tool name and version for top-level invocation.

#### Agent integration
- `app.tools()` — exposes each AXI command as a plain Python function that agent frameworks can consume directly. Compatible with **PydanticAI**, **LangChain**, and the **OpenAI Agents SDK**.
- `tool_spec(fn)` — produces raw JSON schemas (name, description, parameters) for tool integration.
- Session hooks for coding agents: automatically runs the AXI's home view when sessions start in **Claude Code**, **Codex**, and **OpenCode**.
- Agent Skills generation — auto-generates `SKILL.md` files from AXI help text. Supports custom skill text with frontmatter. Replaces `{bin}`, `{usage}`, and `{commands}` placeholders. Managed copies tracked so they're never overwritten unintentionally.

#### Application lifecycle
- `AXI.run(args=None, stdin=None)` — main CLI entry point that dispatches commands, handles errors gracefully, and returns appropriate exit codes.
- `AXI.run_async(...)` — async-compatible variant of run.
- Graceful shutdown on `KeyboardInterrupt` (exit code 130).
- Warnings shown for missing group docstrings at build time.

#### Rendering engine
- Smart multi-line value rendering that preserves newlines while keeping column alignment.
- Truncation with overflow indicator for verbose-mode field limits.
- Properly handles `None`, empty strings, and edge-case whitespace-only values.

#### Installation & setup
- `app.setup(scope="user" | "project")` — one-command installation of session hooks and Agent Skills into agent configuration directories. Idempotent with managed-file markers.
- `app.remove_setup()` — cleanly uninstalls everything fastaxi installed (hooks + skills).
- `app.list_setup_status()` / `app.check_setup_status()` — query current hook/skill status.

### Examples & documentation
- **Todo AXI example** — a complete, runnable todo-tracking CLI demonstrating every major feature: paginated lists, filtering, detail views, creation, marking complete, deletion, and search. Lives in `examples/todo_axi/`.
- **Agent Skills** — pre-built `SKILL.md` files for the Todo AXI, configured for Claude Code and Codex.
- **MkDocs documentation** — hosted at `nerd-smith.github.io/fastaxi`. Sections include: Quickstart, Building AXIs, Connecting to Coding Agents, Agent Framework Tools, API Reference, and Development guide.
- **GitHub Actions workflows**: Docs CI/deploy to GitHub Pages on push to `main`; Publish to PyPI on production release.

### Tooling & development
- **Hatchling** as the build backend.
- **uv** for dependency management and reproducible builds (with `uv.lock`).
- **Ruff** for linting (`D1` docstring enforcement, `TID252` absolute imports). Ban on relative parent imports.
- **basedpyright** with strict type-checking enabled.
- **pytest** with coverage measurement (`--cov`, branch tracking).
- **pre-commit** hooks configured.
- Python 3.10+ required.

[0.1.0]: https://github.com/nerd-smith/fastaxi/releases/tag/v0.1.0
