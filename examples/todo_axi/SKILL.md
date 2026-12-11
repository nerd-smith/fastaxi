---
name: todo-axi
description: "Track todos for the current project. Use the `todo-axi` CLI for this: run `todo-axi` with no arguments to see current state, then follow its suggested commands."
---
<!-- fastaxi managed skill: todo-axi -->

# todo-axi

Track todos for the current project.

## How to use it

- Start with `todo-axi` (no arguments). It prints live state and suggested next commands.
- Output is TOON or CSV, not JSON. List commands print a `count:` line with the total.
- List commands show a few fields by default; pass `--fields a,b` or `--fields all` for more.
- Long text is truncated; the output says so and suggests the same command with `--full`.
- Paginated commands take `--limit` and `--offset`; when a list is cut short, the output suggests the next page.
- Errors are printed on stdout with a hint. Exit code 1 means the command failed; 2 means it was called wrongly (unknown flag, bad value).
- Commands never prompt. Re-running a mutation that already happened is a no-op.
- Run `todo-axi <command> --help` for any command's flags.

## Commands

### todo-axi list

```
todo-axi list - List todos.

usage: todo-axi list [flags]

flags:
  --status <open|done>       Filter by status (default: open)
  --assignee, -a <assignee>  Filter by assignee login
  --limit <limit>            Maximum rows (default: 50)
  --fields <a,b,...|all>     Fields to show (default: id,title,status,due)
  --format <csv|toon>        Output format (default: csv)

available fields: id,title,status,due,assignee,priority

examples:
  todo-axi list --status done
  todo-axi list --assignee alice --fields id,title,due
```

### todo-axi view

```
todo-axi view - Show one todo with its body and comments.

usage: todo-axi view <id> [flags]

arguments:
  <id>  Todo id.

flags:
  --full  Show long text without truncation

examples:
  todo-axi view 42
  todo-axi view 42 --full
```

### todo-axi add

```
todo-axi add - Create a todo.

usage: todo-axi add --title <title> [flags]

flags:
  --title <title>        Short summary (required)
  --due <due>            Due date (YYYY-MM-DD)
  --assignee <assignee>  Assignee login
  --priority <priority>  1 (highest) to 5 (default: 3)
  --full                 Show long text without truncation

examples:
  todo-axi add --title "Ship v1" --due 2026-12-15
```

### todo-axi close

```
todo-axi close - Mark a todo done. Safe to repeat.

usage: todo-axi close <id>

arguments:
  <id>  Todo id.
```
