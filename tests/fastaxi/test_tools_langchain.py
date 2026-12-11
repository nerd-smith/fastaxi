"""LangChain integration test for the single AXI tool."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from langchain_core import tools as lc_tools


class TestLangChain:
    """Verify the tool works when wrapped in LangChain's StructuredTool."""

    @pytest.fixture()
    def langchain_tool(self, tool: Callable[[str], str]) -> Any:
        return lc_tools.StructuredTool.from_function(tool, parse_docstring=True)

    def test_langchain_structured_tool_from_function(
        self,
        langchain_tool: Any,
    ) -> None:
        """GIVEN the AXI tool WHEN wrapped in StructuredTool THEN its name and
        the single command parameter are sensible."""
        assert langchain_tool.name == "sample_axi"
        assert langchain_tool.description.startswith("Track sample tasks")
        assert list(langchain_tool.args_schema.model_fields) == ["command"]

    def test_langchain_invoke_returns_same_text(
        self,
        langchain_tool: Any,
    ) -> None:
        """GIVEN the AXI tool WHEN invoked via .invoke() THEN it returns the
        same text the CLI would print for that command line."""
        out = langchain_tool.invoke({"command": "list --assignee carol"})
        assert out == "result: no open tasks assigned to carol"

        out_done = langchain_tool.invoke({"command": "list --status done"})
        assert "count:" in out_done  # totals present
        assert "sample-axi view <id>" in out_done  # next-step hint

    def test_langchain_empty_command_runs_overview(
        self,
        langchain_tool: Any,
    ) -> None:
        """GIVEN the AXI tool WHEN invoked with no command THEN it runs the
        overview, as the CLI does with no arguments."""
        out = langchain_tool.invoke({})
        assert out.startswith("bin: sample-axi")
