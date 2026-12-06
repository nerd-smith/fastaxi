# todo-axi

An AXI (Agent eXperience Interface) example project — a CLI for tracking todos, built with [fastaxi](https://github.com/nerd-smith/fastaxi).

It ships with seed data so it works out of the box and serves as both a runnable demo and a quick-start template for building your own AXI-based CLIs.

---

## Quick start

> **Note:** this example is a member of the fastaxi uv workspace (see the
> root `pyproject.toml`), so `uv` commands run from this directory use the
> workspace lockfile and the local fastaxi checkout — no separate install
> needed.

### 1. Run the demo

```bash
cd examples/todo_axi
uv run python -m todo_axi
```

Output (overdue items are highlighted in the count):

```text
bin: todo-axi
description: Track todos for the current project
count: 3 of 3 total
overdue: 2
todos[3]{id,title,status,due}:
  41,Fix login redirect,open,2026-11-24
  42,"Write docs, examples",open,2026-12-01
  45,Upgrade pydantic,open,null
help[2]: todo-axi view <id>,todo-axi add --title <title>
```

Running with no arguments shows a live overview — open todos plus suggested next commands.

### 2. Explore available commands

```bash
uv run python -m todo_axi --help
```

The project exposes five commands: `list`, `view`, `add`, `close` and `setup` (agent hooks & skills).

### 3. List todos

Run without arguments for a CSV summary of all open todos:

```bash
uv run python -m todo_axi list
```

```text
id,title,status,due
41,Fix login redirect,open,2026-11-24
42,"Write docs, examples",open,2026-12-01
45,Upgrade pydantic,open,
count: 3 of 3 total
help[1]: todo-axi view <id>
```

Filter by status or assignee:

```bash
uv run python -m todo_axi list --status done
# → 1 result: Set up CI

uv run python -m todo_axi list --assignee alice
# → 2 results: Fix login redirect, Upgrade pydantic
```

Select which fields appear (default shows id, title, status, due):

```bash
uv run python -m todo_axi list --fields id,title,priority --assignee alice
# → Shows only three columns per row
```

### 4. Switch to TOON format

List output supports `--format toon`, which produces [TOON](https://toon-format.readthedocs.io/) — a compact, human-readable encoding designed to save tokens in LLM prompts.

Compare the same command in both formats:

**CSV (default)**

```bash
uv run python -m todo_axi list --fields all --format csv
```

```text
id,title,status,due,assignee,priority
41,Fix login redirect,open,2026-11-24,alice,1
42,"Write docs, examples",open,2026-12-01,bob,2
45,Upgrade pydantic,open,,alice,3
count: 3 of 3 total
help[1]: todo-axi view <id>
```

**TOON**

```bash
uv run python -m todo_axi list --fields all --format toon
```

```text
count: 3 of 3 total
todos[3]{id,title,status,due,assignee,priority}:
  41,Fix login redirect,open,2026-11-24,alice,1
  42,"Write docs, examples",open,2026-12-01,bob,2
  45,Upgrade pydantic,open,,alice,3
help[1]: todo-axi view <id>
```

Key differences:
- **CSV** is ideal for programmatic consumption, spreadsheets, or piping into other tools. Each row is flat.
- **TOON** encodes structure (the header `todos[3]{...}` declares field names once), making it far more token-efficient for LLM prompts. Arrays get repeated headers written just once.

TOON also shines for nested data like a todo's body and comments:

```bash
uv run python -m todo_axi view 42
```

```text
id: 42
title: "Write docs, examples"
status: open
due: 2026-12-01
assignee: bob
priority: 2
body: "Cover the quickstart, the --fields flag and CSV output.\nAdd a section on hooks … (200 of 347 chars)"
comments[2]{author,at,text}:
  bob,"2026-11-20T14:02:00Z",Started on the quickstart
  alice,"2026-11-21T09:15:00Z","Can we add a TOON primer, too?"
help[1]: todo-axi view 42 --full
```

Use `--full` to see the complete body text instead of the truncated version.

### 5. Create a todo

```bash
uv run python -m todo_axi add --title "Ship v1" --due 2026-12-15
```

All Pydantic model fields become flags automatically (`--title`, `--due`, `--assignee`, `--priority`). Output uses TOON to show the created record:

```text
id: 46
title: Ship v1
status: open
due: 2026-12-15
assignee: null
priority: 3
body: ""
comments: []
```

### 6. Close a todo

```bash
uv run python -m todo_axi close 41
# Result: closed

uv run python -m todo_axi close 41  # Safe to repeat
# Result: already closed
```

### 7. Help for any command

```bash
uv run python -m todo_axi list --help
```

---

## Project structure

```
examples/todo_axi/
├── SKILL.md                # Agent skill documentation (rendered by fastaxi)
├── pyproject.toml          # Workspace member package config
├── README.md               # This file
└── src/
    └── todo_axi/
        ├── __init__.py
        ├── __main__.py     # Entry point: `python -m todo_axi`
        ├── cli.py          # Command definitions (the AXI app)
        ├── models.py       # Pydantic models for todos
        ├── store.py        # In-memory store with seed data
        └── tests/
            └── test_todo_axi.py   # End-to-end tests
```

---

## Why this matters

This example demonstrates what fastaxi enables:

- **No argument-parsing boilerplate** — typed functions + Pydantic models become CLI commands automatically.
- **Dependency injection** — the home view's clock comes from `Depends(get_today)` instead of a CLI flag; tests swap it with `app.dependency_overrides[get_today]`.
- **Built-in output formats** — CSV for tabular data, TOON for structured/nested data and compact LLM prompts. Use `--format csv|toon` on any collection query.
- **Skill generation** — `app.render_skill()` produces agent-compatible markdown from docstrings.
- **Error handling** — bad input exits with code 2 and suggests corrections; command errors exit with code 1.
- **Next-step suggestions** — help text recommends follow-up commands automatically.

See the [fastaxi repository](https://github.com/nerd-smith/fastaxi) to learn how to build your own AXI-based CLI.
