"""LangChain integration tests for AXI tools."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from langchain_core import tools as lc_tools
from pydantic import ValidationError as PydanticError


class TestLangChain:
    """Verify tools work when wrapped in LangChain's StructuredTool."""

    @pytest.fixture()
    def langchain_tools(
        self, tools: list[Callable[..., str]]
    ) -> list[Any]:
        return [
            lc_tools.StructuredTool.from_function(t, parse_docstring=True)
            for t in tools
        ]

    def test_langchain_structured_tool_from_function(
        self, langchain_tools: list[Any]
    ) -> None:
        """GIVEN a list of AXI tools WHEN wrapped in StructuredTool THEN the name,
        description, and parameter schema are sensible."""
        by_name = {t.name: t for t in langchain_tools}

        assert "todo_axi_home" in by_name
        assert "todo_axi_list" in by_name

        view = by_name["todo_axi_view"]
        assert view.description.startswith("Show one todo")
        assert "id" in view.args_schema.model_fields  # id is a required field

    def test_langchain_invoke_returns_same_text(
        self, langchain_tools: list[Any]
    ) -> None:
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

    def test_langchain_error_handling(
        self, langchain_tools: list[Any]
    ) -> None:
        """GIVEN an error-prone AXI command tool WHEN called with bad input THEN
        LangChain/Pydantic raises a validation error (not the AXI error text)."""
        by_name = {t.name: t for t in langchain_tools}

        with pytest.raises(PydanticError):
            by_name["todo_axi_view"].invoke(
                {"title": "should-be-id"}
            )  # type: ignore[arg-type]