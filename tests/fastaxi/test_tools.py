"""AXI as a single agent-framework tool.

Frameworks build tools from a function's signature, type hints and docstring.
These tests exercise exactly those (get_type_hints, pydantic.validate_call,
griffe docstring parsing) so they do not depend on any framework.
"""

import asyncio
import inspect
from typing import Any, get_type_hints

from pydantic import validate_call

from fastaxi import AXI
from fastaxi.help import parse_docstring


def test_one_function_named_after_the_app(tool: Any) -> None:
    """
    GIVEN the todo-axi example's tool
    WHEN it is inspected
    THEN it is one function named after the app, taking the command line as a
        single string and returning text
    """
    assert tool.__name__ == tool.__qualname__ == "todo_axi"
    params = inspect.signature(tool).parameters
    assert list(params) == ["command"]
    assert params["command"].default == ""
    hints = get_type_hints(tool)
    assert hints["command"] is str
    assert hints["return"] is str


def test_docstring_lists_the_commands_and_is_framework_readable(
    tool: Any,
) -> None:
    """
    GIVEN the tool's generated docstring
    WHEN it is parsed the way frameworks do (griffe)
    THEN the summary and the command list survive as text, and the command
        argument is documented
    """
    doc = parse_docstring(tool)
    assert doc.summary == "Track todos for the current project"
    assert "todo-axi list - List todos" in doc.description
    assert "todo-axi view - Show one todo" in doc.description
    assert doc.params["command"] == "The arguments to run, as one string."


def test_parses_arguments_like_the_cli(tool: Any) -> None:
    """
    GIVEN the tool
    WHEN it is called with a command line as one string
    THEN it returns the same text the CLI prints, including the CSV metadata
        that the CLI writes to stderr, and it handles shell quoting
    """
    assert (
        tool("list --assignee alice --fields id,title")
        == "id,title\n41,Fix login redirect\n45,Upgrade pydantic\n"
        "count: 2 of 2 total\nhelp[1]: todo-axi view <id>"
    )
    created = tool('add --title "Ship v1" --priority 1')
    assert "Ship v1" in created


def test_empty_string_runs_the_overview(tool: Any) -> None:
    """
    GIVEN the tool
    WHEN it is called with an empty string
    THEN it runs the home view, with the CLI's bin/description header
    """
    assert tool("").startswith(
        "bin: todo-axi\ndescription: Track todos for the current project\n"
        "count: 3 of 3 total\noverdue:",
    )


def test_errors_come_back_as_text(tool: Any) -> None:
    """
    GIVEN the tool
    WHEN it is called with a missing todo, an unknown flag or an unknown
        command
    THEN each returns the CLI's error text
    """
    assert (
        tool("view 99") == "error: todo 99 not found\nhelp[1]: todo-axi list"
    )
    assert tool("list --state done") == (
        "error: unknown flag --state\n"
        "hint: did you mean --status?\n"
        'flags[5]: "--status","--assignee","--limit","--fields","--format"'
    )
    assert tool("nonsense") == (
        "error: unknown command nonsense\ncommands[5]: list,view,add,close,setup"
    )


def test_help_and_version_flags_work(tool: Any) -> None:
    """
    GIVEN the tool
    WHEN it is called with --help or --version
    THEN it returns the same text the CLI prints for them
    """
    assert tool("--version") == "0.1.0"
    assert "usage: todo-axi <command> [flags]" in tool("--help")


def test_works_through_pydantic_validate_call(tool: Any) -> None:
    """
    GIVEN the tool wrapped in pydantic.validate_call, as LangChain and others
        do
    WHEN it is called with the command string
    THEN it returns the same text as calling it directly
    """
    validated = validate_call(tool)
    assert validated("close 45") == "result: closed\nid: 45"


def test_async_commands_work_and_names_are_sanitized() -> None:
    """
    GIVEN an app whose name needs sanitizing and whose command is async
    WHEN the tool runs it
    THEN the function name is a valid identifier and the async command's text
        comes back unchanged
    """
    app = AXI("my-app")

    @app.command()
    async def ping(times: int = 1) -> dict[str, object]:
        """Ping it.

        Args:
            times: How many pings.
        """
        await asyncio.sleep(0)
        return {"pongs": times}

    fn = app.tool()
    assert fn.__name__ == "my_app"
    assert fn("ping --times 3") == "pongs: 3"

    digit = AXI("2fast")
    assert digit.tool().__name__ == "t_2fast"