# Contributing

Thanks for your interest in improving fastaxi! This guide covers how to set up a
development environment, run the checks, and submit changes.

## Reporting issues

Found a bug or have an idea? Open an issue on
[GitHub](https://github.com/nerd-smith/fastaxi/issues) — the issue templates
will walk you through what to include. A good report has:

- **What you expected to happen** and **what actually happened**, including the
  full command and its output.
- **Your environment**: Python version (`python --version`), fastaxi version
  (`fastaxi --version`), and operating system.
- **A minimal reproduction** — a small function or command that shows the
  problem. Repros make issues much faster to diagnose.

For security concerns, don't open a public issue; follow the process in
[SECURITY.md](SECURITY.md) instead.

Community interactions are governed by the
[Code of Conduct](CODE_OF_CONDUCT.md); please read it before participating.

## Setup

The project uses [uv](https://docs.astral.sh/uv/) for dependency management and
requires Python 3.11+.

```
uv sync                # install the package and dev dependencies
uv run pytest          # run the tests with a coverage report
```

Install the pre-commit hooks once per checkout (they run `ruff format` and
`add-trailing-comma` on every commit):

```
uv tool install pre-commit
pre-commit install
```

## Before you open a pull request

CI (`.github/workflows/ci.yml` and `docs.yml`) runs these on every pull
request; make them pass locally first. A `Makefile` wraps each one:

```
make precommit     # pre-commit run --all-files (formatting hooks)
make lint          # uv run ruff check && uv run basedpyright
make test          # uv run pytest — fails below 80% total coverage
                   # (--no-cov skips the check)
make test-example  # the todo-axi example's end-to-end tests
make docs          # zensical build --strict; broken links fail
make check         # all of the above in one go
```

Without `make`, the equivalent commands are:

```
pre-commit run --all-files
uv run ruff check
uv run basedpyright
uv run pytest
uv run --group docs zensical build --strict
```

## Conventions

- **Layout**: package code lives in `src/fastaxi/`; `tests/` mirrors `src/`, so
  the tests for `src/fastaxi/setup/skill.py` are in
  `tests/fastaxi/setup/test_skill.py`. The unit tests build their sample AXI
  from `tests/sample_app.py` (shared through `tests/conftest.py`), never from
  `examples/`. End-to-end tests of the example app live in
  `examples/todo_axi/tests/`.
- **Docstrings**: every public class, function and method needs one; `ruff
  check` enforces it. Use Google style — they feed both the API reference and
  the CLI `--help` output. Each test's docstring describes it as GIVEN / WHEN /
  THEN.
- **Style**: lines are at most 80 characters; `ruff format` (run by the
  pre-commit hook) wraps code. Sibling imports (`from .x`) are fine; reaching up
  (`from ..x`) must be absolute.
- **Types**: the codebase is type-checked in strict mode; keep annotations
  complete.
- **Changelog**: user-visible changes go under `[Unreleased]` in
  `CHANGELOG.md`, following Keep a Changelog conventions.

## Documentation

The site is built with [Zensical](https://zensical.org/). Pages live in
`docs/`, configuration is in `zensical.toml`, and the API reference is generated
from docstrings in `src/`. To preview with live reload:

```
uv run --group docs zensical serve   # http://127.0.0.1:8000
```

See [docs/development.md](docs/development.md) for details.

## Pull requests

- Open a pull request against `main` and link the issue it addresses, if any.
- Keep changes focused; one feature or fix per pull request.
- Fill in the pull request template; the checklist mirrors what CI enforces.
- Pushes to `main` publish the docs to GitHub Pages; pull requests only check
  that the site builds.
- New features should come with tests and a docs page update, and a
  `CHANGELOG.md` entry under `[Unreleased]`.
- Write a clear title and description: what changed, why, and how to verify it.

## Beyond code

Contributions aren't limited to the package itself. You can also help by:

- **Improving the documentation** — typos, clearer explanations, and new guide
  pages in `docs/` are always welcome. The [Quickstart](docs/quickstart.md) and
  [Building AXIs](docs/building-axis.md) are good places to check for gaps.
- **Expanding the examples** — `examples/todo_axi` demonstrates the framework;
  a new example showing a different kind of tool helps others learn.
- **Writing tests** — coverage gaps are tracked in the pytest report; tests for
  error paths and edge cases are especially valuable.
- **Triage** — reproducing reported issues, confirming fixes, and giving
  feedback on open pull requests.
- **Spreading the word** — feedback on the AXI idea, sharing fastaxi, or
  filing issues you hit while using it all count.
