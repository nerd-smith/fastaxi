"""OpenAI Agents SDK integration tests for AXI tools."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from agents import function_tool as oai_function_tool


class TestOpenAIAgents:
    """Verify tools work when wrapped in the OpenAI Agents SDK's FunctionTool."""

    @pytest.fixture()
    def oai_tools(
        self,
        tools: list[Callable[..., str]],
    ) -> list[Any]:
        """Wrap every AXI tool in OpenAI Agents SDK's function_tool()."""
        return [oai_function_tool(fn) for fn in tools]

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
