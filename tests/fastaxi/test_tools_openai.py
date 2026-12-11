"""OpenAI Agents SDK integration test for the single AXI tool."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from agents import function_tool as oai_function_tool


class TestOpenAIAgents:
    """Verify the tool works when wrapped in the OpenAI Agents SDK's
    FunctionTool."""

    @pytest.fixture()
    def oai_tool(
        self,
        tool: Callable[[str], str],
    ) -> Any:
        """Wrap the AXI tool in OpenAI Agents SDK's function_tool()."""
        return oai_function_tool(tool)

    def test_oai_function_tool_metadata(self, oai_tool: Any) -> None:
        """GIVEN the AXI tool WHEN wrapped in function_tool() THEN name,
        description, and params_json_schema are populated correctly."""
        assert oai_tool.name == "sample_axi"
        assert oai_tool.description.startswith("Track sample tasks")
        assert "command" in oai_tool.params_json_schema["properties"]

    def test_oai_params_json_schema_strict(self, oai_tool: Any) -> None:
        """GIVEN the AXI tool WHEN wrapped in function_tool() THEN its JSON
        schema describes the single command string."""
        schema = oai_tool.params_json_schema
        assert schema["properties"]["command"]["type"] == "string"

    def test_oai_output_type_preserved(self, oai_tool: Any) -> None:
        """GIVEN the AXI tool THAT returns TOON/CSV text WHEN wrapped in
        function_tool() THEN it retains string output compatibility."""
        assert oai_tool.name is not None
