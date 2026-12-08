"""PydanticAI integration tests for AXI tools."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pydantic_ai import Agent as PDAIAgent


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
        agent = PDAIAgent("test")
        tool_map: dict[str, Callable[..., Any]] = {}

        for fn in tools:
            agent.tool_plain(fn)
            tool_map[fn.__name__] = fn  # type: ignore[arg-type]

        return agent, tool_map

    def test_pydanticai_tool_registration(
        self,
        agent_with_axi_tools: tuple[Any, dict[str, Any]],
    ) -> None:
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

    def test_pydanticai_tool_schemas_match(
        self,
        agent_with_axi_tools: tuple[Any, dict[str, Any]],
    ) -> None:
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
