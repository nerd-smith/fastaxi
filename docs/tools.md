# Using your tool as an agent-framework tool

`app.tool()` returns your CLI as one plain Python function. It takes the command line as a
single string and returns the same text the CLI prints, so an agent that knows the tool's help
can drive it directly — no adapter, no per-command wrappers:

```python
from todo_axi.cli import app

tool = app.tool()  # named todo_axi

# PydanticAI
agent = Agent("anthropic:claude-sonnet-5-5", tools=[tool])

# LangChain
lc_tool = StructuredTool.from_function(tool)

# OpenAI Agents SDK
oai_tool = function_tool(tool)
```

The function parses its argument exactly like the CLI does — the same `shlex`-style splitting,
flags and errors — and its docstring lists the commands, so frameworks generate a useful tool
description from it:

```python
>>> tool("list --assignee alice --fields id,title")
id,title
41,Fix login redirect
45,Upgrade pydantic
count: 2 of 2 total
help[1]: todo-axi view <id>

>>> tool("view 99")
error: todo 99 not found
help[1]: todo-axi list
```

- An empty string runs the app's overview, like the CLI with no arguments. `--help` and
  `--version` work too.
- Errors come back as text the agent can act on, never as exceptions.
- Async commands and dependency injection work the same as on the CLI.
- The tool is synchronous: it runs the CLI in-process, so don't call it from inside an
  already-running event loop.