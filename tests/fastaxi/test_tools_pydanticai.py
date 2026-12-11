"""PydanticAI integration test for the single AXI tool."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from pydantic_ai import Agent as PDAIAgent


class TestPydanticAI:
    """Verify the tool can be registered with a PydanticAI Agent."""

    @pytest.fixture()
    def agent_with_axi_tool(
        self,
        tool: Callable[[str], str],
    ) -> tuple[Any, Callable[[str], str]]:
        """Create a PydanticAI Agent and attach the AXI tool to it.

        Returns (agent, tool) so we can compare outputs.
        """
        agent = PDAIAgent("test")
        agent.tool_plain(tool)
        return agent, tool

    def test_pydanticai_tool_registration(
        self,
        agent_with_axi_tool: tuple[Any, Callable[[str], str]],
    ) -> None:
        """GIVEN a PydanticAI Agent WHEN the AXI tool is attached via
        @agent.tool_plain THEN it appears in the agent's dynamic toolset with
        correct metadata."""
        agent, _ = agent_with_axi_tool
        tools = agent._function_toolset.tools

        assert "sample_axi" in tools

        schema = tools["sample_axi"].function_schema.json_schema
        assert schema["properties"]["command"]["type"] == "string"

    def test_pydanticai_tool_schemas_match(
        self,
        agent_with_axi_tool: tuple[Any, Callable[[str], str]],
    ) -> None:
        """GIVEN the AXI tool registered via @tool_plain THEN its JSON schema
        has additionalProperties=False (strict mode) and the command parameter
        defaults to the empty string."""
        agent, _ = agent_with_axi_tool

        schema = agent._function_toolset.tools[
            "sample_axi"
        ].function_schema.json_schema

        assert schema.get("additionalProperties") is False
        assert schema["properties"]["command"]["default"] == ""
        assert schema.get("required", []) == []
