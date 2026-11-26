# fastaxi

Build [AXI](https://axi.md) (Agent eXperience Interface) command-line tools from typed Python functions.

AXI is a set of principles for CLIs that AI agents use: compact output, a few fields by default,
totals and next-step hints, explicit empty states, structured errors and a live home view.
With fastaxi you write ordinary functions that return Pydantic models, and it takes care of all
of that. The same commands can also be handed to agent frameworks (PydanticAI, LangChain,
the OpenAI Agents SDK, ...) as tools.

- [Quickstart](#quickstart)
- [What an agent sees](#what-an-agent-sees)
- [Defining commands](#defining-commands)
- [Connecting your tool to coding agents](#connecting-your-tool-to-coding-agents)
- [Using commands as agent-framework tools](#using-commands-as-agent-framework-tools)
- [Testing](#testing)
- [Packaging](#packaging)

## Install

fastaxi is not on PyPI yet. Install it from GitHub:

```
uv add git+https://github.com/jfuller88/fastaxi
```

It needs Python 3.10 or later.

## Quickstart

```python
# todo_axi/cli.py
from typing import Annotated

from pydantic import BaseModel

from fastaxi import AXI, AxiError, Default, Truncate

app = AXI("todo-axi", description="Track todos for the current project", version="0.1.0")


class Todo(BaseModel):
    id: Annotated[int, Default]          # shown in lists by default
    title: Annotated[str, Default]
    status: Annotated[str, Default]
    assignee: str | None = None          # available with --fields
    body: Annotated[str, Truncate(200)] = ""


TODOS = [
    Todo(id=41, title="Fix login redirect", status="open", assignee="alice"),
    Todo(id=42, title="Write docs, examples", status="open", body="Cover the quickstart..."),
]


@app.home(next_steps=["{bin} view <id>"])
def home() -> list[Todo]:
    """Open todos."""
    return [t for t in TODOS if t.status == "open"]


@app.command(name="list", next_steps=["{bin} view <id>"], empty="no todos match")
def list_todos(status: str = "open", assignee: str | None = None) -> list[Todo]:
    """List todos.

    Args:
        status: Filter by status.
        assignee: Filter by assignee login.

    Examples:
        {bin} list --status done
        {bin} list --assignee alice --fields id,title
    """
    return [t for t in TODOS if t.status == status and assignee in (None, t.assignee)]


@app.command()
def view(id: int) -> Todo:
    """Show one todo.

    Args:
        id: Todo id.
    """
    for todo in TODOS:
        if todo.id == id:
            return todo
    raise AxiError(f"todo {id} not found", help=["todo-axi list"])
```

Make it a command:

```python
# todo_axi/__main__.py
from todo_axi.cli import app

def main() -> None:
    app.run()
```

```toml
# pyproject.toml
[project.scripts]
todo-axi = "todo_axi.__main__:main"
```

A fuller version, with dates, comments, a create command and tests, lives in
[examples/todo_axi](examples/todo_axi). Try it with:

```
cd examples
uv run python -m todo_axi
```

## What an agent sees

All output below is from the example app.

**No arguments: a live overview, not a usage page.**

```
$ todo-axi
bin: todo-axi
description: Track todos for the current project
count: 3 of 3 total
overdue: 1
todos[3]{id,title,status,due}:
  41,Fix login redirect,open,2026-11-24
  42,"Write docs, examples",open,2026-12-01
  45,Upgrade pydantic,open,null
help[2]: todo-axi view <id>,todo-axi add --title <title>
```

**Lists of flat records are CSV**, so agents can pipe them through `grep`, `cut` or `awk`.
The total and suggested next commands go to stderr:

```
$ todo-axi list --assignee alice --fields id,title,due
id,title,due
41,Fix login redirect,2026-11-24
45,Upgrade pydantic,
count: 2 of 2 total
help[1]: todo-axi view <id>
```

Ask for [TOON](https://toonformat.dev) instead with `--format toon`:

```
$ todo-axi list --format toon --limit 2
count: 2 of 3 total
todos[2]{id,title,status,due}:
  41,Fix login redirect,open,2026-11-24
  42,"Write docs, examples",open,2026-12-01
help[1]: todo-axi view <id>
```

**Single records are TOON.** Long text is cut, and the output says how to get the rest:

```
$ todo-axi view 42
id: 42
title: "Write docs, examples"
status: open
due: 2026-12-01
assignee: bob
priority: 2
body: "Cover the quickstart, the --fields flag and CSV output.\nAdd a section on hooks so agents pick up the dashboard at session start, plus a short FAQ comparing TOON with JSON and explaining when CSV is ch…"
body_truncated: 200 of 347 chars
comments[2]{author,at,text}:
  bob,"2026-11-20T14:02:00Z",Started on the quickstart
  alice,"2026-11-21T09:15:00Z","Can we add a TOON primer, too?"
help[1]: todo-axi view 42 --full
```

**Nothing found is said explicitly** (exit 0):

```
$ todo-axi list --assignee carol
result: no open todos assigned to carol
```

**Errors go to stdout with a fix.** Exit code 1 means the command failed; 2 means it was called
wrongly:

```
$ todo-axi view 99
error: todo 99 not found
help[1]: todo-axi list

$ todo-axi list --state done
error: unknown flag --state
hint: did you mean --status?
flags[5]: "--status","--assignee","--limit","--fields","--format"

$ todo-axi add --title "Ship v1" --priority 9
error: invalid value for --priority
hint: Input should be less than or equal to 5 (got 9)
```

**Help is short and generated from your code:**

```
$ todo-axi list --help
todo-axi list - List todos.

usage: todo-axi list [flags]

flags:
  --status <open|done>    Filter by status (default: open)
  --assignee, -a <login>  Filter by assignee login
  --limit <limit>         Maximum rows (default: 50)
  --fields <a,b,...|all>  Fields to show (default: id,title,status,due)
  --format <csv|toon>     Output format (default: csv)

available fields: id,title,status,due,assignee,priority

examples:
  todo-axi list --status done
  todo-axi list --assignee alice --fields id,title,due
```

## Defining commands

### Return plain data

Commands return ordinary values; fastaxi converts them. A record can be a pydantic model,
a dataclass, a `TypedDict`, a `NamedTuple`, or a plain class with annotated attributes:

```python
@dataclass
class Book:
    id: Annotated[int, Default]
    title: Annotated[str, Default]
    published: date
    blurb: Annotated[str, Truncate(300)] = ""

@app.command()
def books() -> list[Book]:
    """List books."""
    return db.books()
```

The return annotation decides the output:

| Return type | Output |
|---|---|
| `list[R]`, where every field of the record `R` is a plain value | CSV, with the count and suggestions on stderr |
| `list[R]`, where `R` has nested fields | TOON table |
| `R` (one record) | TOON detail view |
| anything else (`dict`, `str`, ...) | TOON (a `str` is printed as-is) |

Annotate the return type: default fields, `--fields`, `--full` and CSV all come from it. An
unannotated command that returns a list is shown in full, as TOON.

You can override the choice. The order of precedence is: the `--format` flag, then
`@app.command(response_format="toon")`, then `AXI(response_format=...)`, then the inferred
format. The home view is always TOON.

### Totals, suggestions and empty results

Static extras go on the decorator. `{bin}` becomes the tool name, and `<placeholders>` stand
for values the agent fills in:

```python
@app.command(name="list", next_steps=["{bin} view <id>"], empty="no todos match")
def list_todos(limit: int = 50) -> list[Todo]:
    """List todos."""
    return db.query(limit=limit)
```

When the extras depend on the data, call `fastaxi.response` inside the command; the return
value stays plain:

```python
from fastaxi import response

@app.command(name="list", next_steps=["{bin} view <id>"])
def list_todos(status: str = "open", limit: int = 50) -> list[Todo]:
    """List todos."""
    response.total(db.count(status))                    # "count: 50 of 213 total"
    response.summary(overdue=db.count_overdue())        # extra aggregates, shown as keys
    response.empty(f"no {status} todos")                # shown if the list is empty (exit 0)
    if status == "blocked":
        response.next_steps("{bin} unblock <id>")       # added to the decorator's
    return db.query(status, limit)
```

Without `response.total()`, the count is the number of items returned. On an empty list,
only the suggestions added with `response.next_steps()` are shown, since the decorator's
(such as `view <id>`) rarely apply when nothing was found.

### Default fields and `--fields`

AXI lists show three or four fields by default. Choose them by marking fields with
`Default`:

```python
class Todo(BaseModel):
    id: Annotated[int, Default]
    title: Annotated[str, Default]
    status: Annotated[str, Default]
    assignee: str | None = None
    priority: int = 3
```

Alternatively, pass `@app.command(default_fields=["id", "title"])`. If you set neither,
fastaxi picks an id-like field, a title or name, a status, and then other required fields.
More than four defaults is an error when the command is registered; raise the limit with
`max_default_fields=`.

Agents get the other fields with `--fields id,assignee` or `--fields all`, and reach nested
models with dotted paths such as `--fields id,author.login`.

### Long text

```python
body: Annotated[str, Truncate(500)] = ""
```

Long values are cut to 500 characters, and the command gets a `--full` flag automatically.

### Errors and idempotent actions

```python
@app.command()
def close(id: int) -> CloseResult:
    """Mark a todo done. Safe to repeat."""
    todo = db.get(id)
    if todo is None:
        raise AxiError(f"todo {id} not found", hint="ids come from `todo-axi list`", help=["todo-axi list"])
    if todo.closed:
        return CloseResult(result="already closed", id=id)   # repeat = no-op, exit 0
    db.close(id)
    return CloseResult(result="closed", id=id)
```

`AxiError` exits with 1, or with `code=`. Any other exception becomes
`error: internal error (TypeName)` without leaking details. Set `AXI_DEBUG=1` to print the
traceback to stderr.

### Arguments and flags

Parameters without a default are positional arguments, and parameters with a default are
flags. Values are converted and validated by Pydantic, including `Literal`, `Enum`, dates,
lists (`--tag a,b` or a repeated `--tag`) and `Field` constraints. `bool` flags also accept
`--no-<name>`.

```python
from fastaxi import Arg, Flag

@app.command()
def assign(
    id: Annotated[int, Arg(help="Todo id")],
    to: Annotated[str, Flag(metavar="login", aliases=["-t"], old_names=["--owner"])],
    notify: bool = True,
) -> Todo: ...
```

`old_names` are rejected with a hint that the flag was renamed.

A Pydantic model parameter becomes one flag per field:

```python
class NewTodo(BaseModel):
    title: str = Field(description="Short summary")
    priority: int = Field(default=3, ge=1, le=5, description="1 (highest) to 5")

@app.command()
def add(todo: NewTodo) -> Todo:
    """Create a todo."""
    return db.create(todo)
```

```
$ todo-axi add --title "Ship v1" --priority 2
```

### Help text

fastaxi takes help text from these sources, highest priority first:

1. `Arg(help=...)` and `Flag(help=...)`
2. The function's docstring, in Google, NumPy or Sphinx style. An `Examples:` section becomes
   the examples in `--help`, and `{bin}` is replaced with the tool's name.
3. `Field(description=...)` on model parameters

### Groups and async

```python
repo = app.group("repo", help="Repository commands")

@repo.command(name="ls")
async def repo_ls() -> list[Repo]:      # async commands work too
    ...
```

```
$ my-axi repo ls
```

## Connecting your tool to coding agents

Every AXI has a `setup` command that connects it to Claude Code, Codex and OpenCode.

**Session hooks** run your home view when an agent session starts, so the agent sees current
state without spending a turn on it:

```
$ todo-axi setup hooks
setup: hooks installed
scope: user
command: todo-axi
targets[4]{agent,status,path}:
  claude-code,installed,~/.claude/settings.json
  codex,installed,~/.codex/hooks.json
  codex-feature,installed,~/.codex/config.toml
  opencode,installed,~/.config/opencode/plugins/axi-todo-axi.js
help[2]: todo-axi setup status,todo-axi setup uninstall
```

**Agent Skill.** `setup skill` installs a `SKILL.md` generated from your help text to
`.claude/skills/` (Claude Code) and `.agents/skills/` (Codex). OpenCode reads both.

```
$ todo-axi setup skill
setup: skill installed
scope: user
targets[2]{agent,status,path}:
  claude-code-skill,installed,~/.claude/skills/todo-axi/SKILL.md
  agents-skill,installed,~/.agents/skills/todo-axi/SKILL.md
help[2]: todo-axi setup status,todo-axi setup uninstall
```

All `setup` commands:
- Accept `--scope project` to install into the current repository instead of your user config.
- Are safe to re-run.
- Touch only this tool's entries: other hooks are kept, and a `SKILL.md` that fastaxi did not
  write is never overwritten.

`setup status` shows what's installed, and `setup uninstall` removes it.

Hooks run the installed executable, so run `setup hooks` from the installed command, not
from `python -m`.

### Custom skill text

```python
app = AXI(
    "todo-axi",
    description="Track todos",
    skill=Path(__file__).parent / "SKILL.md",       # or a string
    skill_description="Track todos. Use when the user mentions tasks or todos.",
)
```

```markdown
# Working with todos

Always run `{bin}` first to see what is open.

{usage}

## Commands

{commands}
```

- Text without frontmatter gets a generated `name`/`description` header. `skill_description`
  overrides the description.
- Text that starts with `---` frontmatter is used as-is. It must set `name` and `description`.
- `{bin}` becomes the tool name, `{usage}` the standard notes on reading AXI output, and
  `{commands}` the generated command reference, so hand-written skills stay in sync with the
  CLI.

### Keeping a SKILL.md in your repository

`app.render_skill()` returns the SKILL.md text. Write it to a file, and add a test that keeps it
in sync with the CLI:

```python
from pathlib import Path
from todo_axi.cli import app

def test_skill_is_up_to_date():
    assert Path("skills/todo-axi/SKILL.md").read_text() == app.render_skill()
```

## Using commands as agent-framework tools

`app.tools()` returns each command as a plain Python function with a real signature, type hints
and docstring. Agent frameworks read exactly these to build tools, so no adapter is needed:

```python
from todo_axi.cli import app

tools = app.tools()   # todo_axi_home, todo_axi_list, todo_axi_view, todo_axi_add, todo_axi_close

# PydanticAI
agent = Agent("anthropic:claude-sonnet-5-5", tools=tools)

# LangChain
lc_tools = [StructuredTool.from_function(t) for t in tools]

# OpenAI Agents SDK
oa_tools = [function_tool(t) for t in tools]
```

A tool takes the same arguments as the CLI command and returns the same text. For CSV, the
count and suggestions follow the rows:

```python
>>> todo_axi_list(assignee="alice", fields=["id", "title", "due"])
id,title,due
41,Fix login redirect,2026-11-24
45,Upgrade pydantic,
count: 2 of 2 total
help[1]: todo-axi view <id>

>>> todo_axi_view(id=99)
error: todo 99 not found
help[1]: todo-axi list
```

- Pydantic-model parameters are flattened into their fields, as on the CLI. List commands
  also take `fields`, and commands with truncated text take `full`.
- Errors are returned as text the agent can act on. Pass `app.tools(errors="raise")` to get
  `fastaxi.tools.AxiToolError` instead.
- Async commands become async tools.
- Choose what's exposed with `include=["list", "view"]`, `exclude=[...]`, `prefix="todo"` and
  `home=False`. `setup` is never included.

For raw tool-calling APIs, `tool_spec` gives the name, description and JSON schema:

```python
>>> from fastaxi.tools import tool_spec
>>> spec = tool_spec(todo_axi_view)
>>> spec.name
'todo_axi_view'
>>> spec.parameters
{'properties': {'id': {'description': 'Todo id', 'title': 'Id', 'type': 'integer'},
                'full': {'default': False, 'description': 'Return long text without truncation',
                         'title': 'Full', 'type': 'boolean'}},
 'required': ['id'], 'title': 'todo_axi_view_args', 'type': 'object'}
```

## Testing

`app.invoke()` runs your app in-process and returns stdout, stderr and the exit code separately:

```python
from todo_axi.cli import app

run = app.invoke


def test_list_is_csv() -> None:
    r = run("list --status open")
    assert r.exit_code == 0
    assert r.stdout.splitlines()[0] == "id,title,status"
    assert r.stderr.startswith("count:")


def test_unknown_todo() -> None:
    r = run("view 99")
    assert r.exit_code == 1
    assert r.stdout.startswith("error: todo 99 not found")
```

The first `invoke()` also checks your docstrings against the signatures. A docstring that
documents a parameter which no longer exists fails the test, and `AXI(strict_docs=True)` also
fails on parameters without help text.

## Packaging

- **Upgrading.** fastaxi does not ship an updater; users upgrade with the tool they installed
  with (`uv tool upgrade pkg`, `pipx upgrade pkg`). `AXI(builtins=False)` removes `setup`.

## Development

```
uv sync
uv run pytest
uv run ruff check
uv run basedpyright
```
