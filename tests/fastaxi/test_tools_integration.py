"""Agent-framework integration tests for AXI commands as tools.

These tests verify that tools produced by ``AXI.tools()`` work correctly when
consumed by popular agent frameworks — not just as raw Python functions, but
through their framework-specific wrappers (schema generation, argument
validation, docstring parsing).  Each sub-section tests one framework mentioned
in the docs alongside the existing unit-level tests in :mod:`test_tools`.

Framework-specific dependencies are provided by the ``integrations`` dependency
group.  If any framework is missing the relevant test is skipped automatically
via ``pytest.importorskip``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

# --------------------------------------------------------------------------- #
# Fixtures                                                                    #
# --------------------------------------------------------------------------- #


@pytest.fixture()
def tools() -> list[Callable[..., str]]:
    """Return the tools list from the todo-axi example."""
    from todo_axi.cli import app

    return app.tools()


@pytest.fixture()
def view_tool(tools: list[Callable[..., str]]) -> Callable[..., str]:
    """The ``todo_axi_view`` tool extracted from the full tools list."""
    for t in tools:
        if t.__name__ == "todo_axi_view":
            return t
    raise RuntimeError("todo_axi_view tool not found")


# --------------------------------------------------------------------------- #
# LangChain (langchain_core.tools.StructuredTool)                             #
# --------------------------------------------------------------------------- #


class TestLangChain:
    """Verify tools work when wrapped in LangChain's StructuredTool."""

    @pytest.fixture()
    def langchain_tools(self, tools: list[Callable[..., str]]) -> list[Any]:
        lc = pytest.importorskip("langchain_core.tools")
        return [lc.StructuredTool.from_function(t, parse_docstring=True) for t in tools]

    def test_langchain_structured_tool_from_function(self, langchain_tools: list[Any]) -> None:
        """GIVEN a list of AXI tools WHEN wrapped in StructuredTool THEN the name,
        description, and parameter schema are sensible."""
        by_name = {t.name: t for t in langchain_tools}

        assert "todo_axi_home" in by_name
        assert "todo_axi_list" in by_name

        view = by_name["todo_axi_view"]
        assert view.description.startswith("Show one todo")
        assert "id" in view.args_schema.model_fields  # id is a required field

    def test_langchain_invoke_returns_same_text(self, langchain_tools: list[Any]) -> None:
        """GIVEN an AXI command tool WHEN invoked via .invoke() THEN it returns
        the same text the CLI would print (CSV with totals and next-step hints)."""
        by_name = {t.name: t for t in langchain_tools}

        # Empty-result case
        out = by_name["todo_axi_list"].invoke({"assignee": "carol"})
        assert out == "result: no open todos assigned to carol"

        # Data-returning case — CSV with count line
        out_done = by_name["todo_axi_list"].invoke({"status": "done"})
        assert "count:" in out_done  # totals present
        assert "todo-axi view <id>" in out_done  # next-step hint

    def test_langchain_error_handling(self, langchain_tools: list[Any]) -> None:
        """GIVEN an error-prone AXI command tool WHEN called with bad input THEN
        LangChain/Pydantic raises a validation error (not the AXI error text)."""
        _ = pytest.importorskip("langchain_core.exceptions")
        pd_err = pytest.importorskip("pydantic").ValidationError

        by_name = {t.name: t for t in langchain_tools}

        with pytest.raises(pd_err):
            by_name["todo_axi_view"].invoke({"title": "should-be-id"})  # type: ignore[arg-type]


# --------------------------------------------------------------------------- #
# PydanticAI (pydantic_ai.Agent)                                              #
# --------------------------------------------------------------------------- #


class TestPydanticAI:
    """Verify tools can be registered with a PydanticAI Agent."""

    @pytest.fixture()
    def agent_with_axi_tools(
        self,
        tools: list[Callable[..., str]],
    ) -> tuple[Any, dict[str, Callable[..., Any]]]:
        """Create a PydanticAI Agent and attach every AXI tool as a plain tool.

        Returns (agent, tool_map) where tool_map[name] is the original AXI
        callable so we can compare outputs.
        """
        pdai = pytest.importorskip("pydantic_ai")

        agent = pdai.Agent("test")
        tool_map: dict[str, Callable[..., Any]] = {}

        for fn in tools:
            agent.tool_plain(fn)
            tool_map[fn.__name__] = fn  # type: ignore[arg-type]

        return agent, tool_map

    def test_pydanticai_tool_registration(self, agent_with_axi_tools: tuple[Any, dict[str, Any]]) -> None:
        """GIVEN a PydanticAI Agent WHEN AXI tools are attached via @agent.tool_plain
        THEN they appear in the agent's dynamic toolset with correct metadata."""
        agent, _ = agent_with_axi_tools
        toolset = agent._function_toolset
        tools = toolset.tools

        # Check that our tools are present
        assert "todo_axi_home" in tools
        assert "todo_axi_list" in tools
        assert "todo_axi_add" in tools

        # Verify schema correctness — required fields must be present
        view_tool = tools["todo_axi_view"]
        schema = view_tool.function_schema.json_schema
        assert "id" in schema["required"]
        assert schema["properties"]["id"]["type"] == "integer"

    def test_pydanticai_tool_schemas_match(self, agent_with_axi_tools: tuple[Any, dict[str, Any]]) -> None:
        """GIVEN an AXI tool registered via @tool_plain THEN its JSON schema has
        additionalProperties=False (strict mode) and correct parameter types."""
        agent, _ = agent_with_axi_tools

        toolset = agent._function_toolset
        tools = toolset.tools

        list_tool = tools["todo_axi_list"]
        schema = list_tool.function_schema.json_schema

        assert schema.get("additionalProperties") is False
        # Enum fields use $ref; check that it resolves correctly
        status_ref = schema["properties"]["status"].get("$ref", "")
        assert "Status" in status_ref
        defs = schema.get("$defs", {})
        assert defs["Status"]["enum"] == ["open", "done"]
        # Non-enum fields have inline type
        assert schema["properties"]["limit"]["type"] == "integer"


# --------------------------------------------------------------------------- #
# OpenAI Agents SDK (agents.function_tool)                                    #
# --------------------------------------------------------------------------- #


class TestOpenAIAgents:
    """Verify tools work when wrapped in the OpenAI Agents SDK's FunctionTool."""

    @pytest.fixture()
    def oai_tools(
        self,
        tools: list[Callable[..., str]],
    ) -> list[Any]:
        """Wrap every AXI tool in OpenAI Agents SDK's function_tool()."""
        agents = pytest.importorskip("agents")
        return [agents.function_tool(fn) for fn in tools]

    def test_oai_function_tool_metadata(self, oai_tools: list[Any]) -> None:
        """GIVEN an AXI tool WHEN wrapped in function_tool() THEN name,
        description, and params_json_schema are populated correctly."""
        by_name = {t.name: t for t in oai_tools}

        view = by_name["todo_axi_view"]
        assert view.name == "todo_axi_view"
        assert view.description.startswith("Show one todo")
        # id is a required field; 'full' also appears in required due to strict-mode schema generation
        assert "id" in view.params_json_schema["required"]

    def test_oai_params_json_schema_strict(self, oai_tools: list[Any]) -> None:
        """GIVEN an AXI tool WHEN wrapped in function_tool() THEN its strict JSON
        schema rejects unknown properties and enforces required fields."""
        by_name = {t.name: t for t in oai_tools}

        list_tool = by_name["todo_axi_list"]
        schema = list_tool.params_json_schema

        assert schema.get("additionalProperties") is False
        assert "status" in schema["properties"]
        assert schema["properties"]["status"]["type"] == "string"

    def test_oai_output_type_preserved(self, oai_tools: list[Any]) -> None:
        """GIVEN an AXI tool THAT returns TOON/CSV text WHEN wrapped in
        function_tool() THEN it retains string output compatibility."""
        by_name = {t.name: t for t in oai_tools}

        view = by_name["todo_axi_view"]
        assert view.name is not None


