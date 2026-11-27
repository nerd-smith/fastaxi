"""AXI commands as agent-framework tools.

Frameworks build tools from a function's signature, type hints and docstring.
These tests exercise exactly those (get_type_hints, pydantic.validate_call,
griffe docstring parsing) so they do not depend on any framework."""

import asyncio
import inspect
from collections.abc import Callable
from typing import Any, get_type_hints

import pytest
from pydantic import validate_call

from fastaxi import AXI, DefinitionError
from fastaxi.help import parse_docstring
from fastaxi.tools import AxiToolError, tool_spec


@pytest.fixture
def tools() -> dict[str, Callable[..., Any]]:
    from todo_axi.cli import app

    return {t.__name__: t for t in app.tools()}


def test_one_tool_per_command_plus_home_without_builtins(
    tools: dict[str, Callable[..., Any]],
) -> None:
    """
    GIVEN the todo-axi example
    WHEN it is turned into tools
    THEN there is one tool per command plus the home view, and no setup tools
    """
    assert list(tools) == [
        "todo_axi_home",
        "todo_axi_list",
        "todo_axi_view",
        "todo_axi_add",
        "todo_axi_close",
    ]


def test_signature_type_hints_and_docstring_are_framework_readable(
    tools: dict[str, Callable[..., Any]],
) -> None:
    """
    GIVEN the tool for a command that takes a pydantic model
    WHEN its signature, type hints and docstring are inspected the way
        frameworks do
    THEN the model's fields are parameters, with their defaults and constraints
    AND the docstring gives the summary and help for each parameter
    """
    fn = tools["todo_axi_add"]
    params = inspect.signature(fn).parameters
    assert list(params) == [
        "title",
        "due",
        "assignee",
        "priority",
        "full",
    ]  # model param flattened
    assert params["title"].default is inspect.Parameter.empty
    assert params["priority"].default == 3
    hints = get_type_hints(fn, include_extras=True)
    assert hints["return"] is str
    assert "1 (highest) to 5" in repr(hints["priority"])

    doc = parse_docstring(
        fn,
    )  # what PydanticAI and the OpenAI Agents SDK do (griffe)
    assert doc.summary == "Create a todo."
    assert doc.params["title"] == "Short summary."
    assert doc.params["full"] == "Return long text without truncation."


def test_works_through_pydantic_validate_call(
    tools: dict[str, Callable[..., Any]],
) -> None:
    """
    GIVEN the list tool wrapped in pydantic.validate_call, as LangChain and
        others do
    WHEN it is called with keyword arguments
    THEN it returns the same CSV text and metadata as the CLI
    """
    validated = validate_call(tools["todo_axi_list"])
    out = validated(status="done", fields=["id", "title"])
    assert (
        out
        == "id,title\n40,Set up CI\ncount: 1 of 1 total\nhelp[1]: todo-axi view <id>"
    )


def test_outputs_match_the_cli(tools: dict[str, Callable[..., Any]]) -> None:
    """
    GIVEN the todo-axi example's tools
    WHEN the home, view, close and list tools are called
    THEN they return the CLI's text, without the home view's bin/description
        header
    AND the truncation hint says to call the tool again with full=true
    """
    assert tools["todo_axi_home"]().startswith(
        "count: 3 of 3 total\noverdue:",
    )  # no bin/description header
    detail = tools["todo_axi_view"](id=42)
    assert '… (200 of 347 chars)"\n' in detail
    assert detail.endswith("help[1]: call todo_axi_view again with full=true")
    assert "chars)" not in tools["todo_axi_view"](id=42, full=True)
    assert tools["todo_axi_close"](id=45) == "result: closed\nid: 45"
    assert (
        tools["todo_axi_list"](assignee="carol")
        == "result: no open todos assigned to carol"
    )


def test_errors_are_returned_as_text(
    tools: dict[str, Callable[..., Any]],
) -> None:
    """
    GIVEN the todo-axi example's tools
    WHEN they are called for a missing todo, with bad or missing values, an
        unknown argument, or an unknown field
    THEN each returns the error as text, naming arguments as tool arguments, not
        CLI flags
    """
    assert (
        tools["todo_axi_view"](id=99)
        == "error: todo 99 not found\nhelp[1]: todo-axi list"
    )
    assert tools["todo_axi_add"](title="x", priority=9) == (
        "error: invalid value for priority\nhint: Input should be less than or equal to 5 (got 9)"
    )
    assert tools["todo_axi_add"]().startswith(
        "error: missing required argument title",
    )
    assert tools["todo_axi_list"](state="done") == (
        "error: unknown argument state\nhint: did you mean status?\narguments[4]: assignee,fields,limit,status"
    )
    assert tools["todo_axi_list"](fields=["nope"]).startswith(
        "error: unknown field nope",
    )


def test_errors_can_raise_instead() -> None:
    """
    GIVEN tools built with errors="raise"
    WHEN a call fails
    THEN it raises AxiToolError with the error text
    """
    from todo_axi.cli import app

    view = {t.__name__: t for t in app.tools(errors="raise")}["todo_axi_view"]
    with pytest.raises(AxiToolError, match="todo 99 not found"):
        view(id=99)


def test_tool_spec_for_raw_apis(tools: dict[str, Callable[..., Any]]) -> None:
    """
    GIVEN a tool built by AXI.tools()
    WHEN tool_spec() is called on it
    THEN it gives the name, CLI command, a description without Args, and a JSON
        schema
    AND tool_spec() on any other function raises TypeError
    """
    spec = tool_spec(tools["todo_axi_view"])
    assert spec.name == "todo_axi_view"
    assert spec.command == "todo-axi view"
    assert spec.description.startswith(
        "Show one todo with its body and comments.",
    )
    assert "Args:" not in spec.description
    assert spec.parameters["required"] == ["id"]
    assert spec.parameters["properties"]["full"] == {
        "default": False,
        "description": "Return long text without truncation",
        "title": "Full",
        "type": "boolean",
    }
    with pytest.raises(TypeError):
        tool_spec(len)


def test_selection_prefix_async_and_collisions() -> None:
    """
    GIVEN an app with an async command and a command in a group
    WHEN tools are built with an empty prefix, include= or exclude=
    THEN the tool names and selection follow those options, and async commands
        give async tools
    AND two commands that map to the same tool name raise DefinitionError
    """
    app = AXI("svc")

    @app.command()
    async def ping(times: int = 1) -> dict[str, object]:
        """Ping it.

        Args:
            times: How many pings.
        """
        return {"pongs": times}

    group = app.group("db")

    @group.command(name="ls")
    def db_ls() -> dict[str, object]:
        """List databases."""
        return {"dbs": 0}

    names = [t.__name__ for t in app.tools(prefix="")]
    assert names == ["ping", "db_ls"]
    only = app.tools(include=["db ls"])
    assert [t.__name__ for t in only] == ["svc_db_ls"]
    ping_tool = app.tools(exclude=["db ls"])[0]
    assert inspect.iscoroutinefunction(ping_tool)
    assert asyncio.run(ping_tool(times=3)) == "pongs: 3"

    clash = AXI("x")

    @clash.command(name="a-b")
    def one() -> dict[str, object]:
        """One."""
        return {}

    @clash.command(name="a_b")
    def two() -> dict[str, object]:
        """Two."""
        return {}

    with pytest.raises(DefinitionError, match="x_a_b"):
        clash.tools()
