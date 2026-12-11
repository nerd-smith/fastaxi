"""Built-in pagination: ``paginate=True`` and the ``--limit``/``--offset`` controls."""

from typing import Any

import pytest
from pydantic import BaseModel

from fastaxi import AXI, DefinitionError, Response


class Item(BaseModel):
    """A flat record to page through."""

    id: int
    name: str


def make_app() -> AXI:
    pagetest_axi = AXI("pagetest-axi", version="0.0.1")

    @pagetest_axi.command(paginate=True)
    def items() -> list[Item]:
        """List items."""
        return [Item(id=i, name=f"n{i}") for i in range(120)]

    @pagetest_axi.command(paginate=True)
    def mine(limit: int = 10, offset: int = 0) -> tuple[list[Item], Response]:
        """Page at the source.

        Args:
            limit: Rows to show.
            offset: Rows to skip.
        """
        all_items = [Item(id=i, name=f"n{i}") for i in range(120)]
        return all_items[offset : offset + limit], Response(
            total=len(all_items),
        )

    @pagetest_axi.command()
    def plain(limit: int = 50) -> list[Item]:
        """No pagination.

        Args:
            limit: Rows to show.
        """
        return [Item(id=i, name=f"n{i}") for i in range(limit)]

    @pagetest_axi.command(paginate=True)
    def one() -> Item:
        """One item, not a list."""
        return Item(id=1, name="x")

    return pagetest_axi


@pytest.fixture
def run() -> Any:
    return make_app().invoke


def test_framework_pages_the_list(run: Any) -> None:
    """
    GIVEN a paginated command that returns 120 items
    WHEN it is run with no flags
    THEN the first 50 are shown, the count is exact, and the next page is
        suggested
    """
    result = run("items")
    rows = result.stdout.strip().splitlines()
    assert len(rows) - 1 == 50  # header plus 50 rows
    assert "count: 50 of 120 total" in result.stderr
    assert "help[1]: pagetest-axi items --offset 50" in result.stderr


def test_offset_takes_the_next_page(run: Any) -> None:
    """
    GIVEN a paginated command
    WHEN it is run with --offset past the first page
    THEN the right slice is shown and no further page is suggested at the end
    """
    result = run("items --limit 10 --offset 110")
    rows = result.stdout.strip().splitlines()
    assert len(rows) - 1 == 10
    assert "count: 10 of 120 total" in result.stderr
    assert "--offset" not in result.stderr


def test_inline_and_default_values(run: Any) -> None:
    """
    GIVEN a paginated command
    WHEN --limit is given inline with =
    THEN the value is read like any other flag value
    """
    result = run("items --limit=3")
    assert len(result.stdout.strip().splitlines()) - 1 == 3
    assert "count: 3 of 120 total" in result.stderr


def test_bad_page_values_exit_2(run: Any) -> None:
    """
    GIVEN a paginated command
    WHEN --limit or --offset gets a non-integer or a negative value
    THEN the run fails with exit code 2 and a hint
    """
    for args in ("items --limit abc", "items --offset -1", "items --limit 1.5"):
        result = run(args)
        assert result.exit_code == 2, args
        assert "error:" in result.stdout
        assert "hint:" in result.stdout


def test_declared_params_page_at_the_source(run: Any) -> None:
    """
    GIVEN a paginated command that declares limit and offset itself
    WHEN it is run with --limit
    THEN the values reach the function, fastaxi does not slice, and the
        command's own Response.total is used
    """
    result = run("mine --limit 5")
    assert len(result.stdout.strip().splitlines()) - 1 == 5
    assert "count: 5 of 120 total" in result.stderr


def test_half_declared_params_is_a_definition_error() -> None:
    """
    GIVEN a command that declares only limit
    WHEN it is registered with paginate=True
    THEN registration fails with a DefinitionError
    """
    test_axi = AXI("test-axi", version="0.0.1")
    with pytest.raises(DefinitionError, match="both .limit. and .offset."):

        @test_axi.command(paginate=True)
        def half(limit: int = 5) -> list[Item]:
            """Half-declared.

            Args:
                limit: Rows.
            """
            return []


def test_non_list_results_pass_through(run: Any) -> None:
    """
    GIVEN a paginated command that returns a single record
    WHEN it is run
    THEN the output is the detail view, unpaged
    """
    result = run("one")
    assert result.exit_code == 0
    assert "id: 1" in result.stdout


def test_empty_page_says_so(run: Any) -> None:
    """
    GIVEN a paginated command
    WHEN --offset is past the end
    THEN the empty message is shown and it still exits 0
    """
    result = run("items --offset 200")
    assert result.exit_code == 0
    assert "no items found" in result.stdout


def test_help_lists_the_page_flags(run: Any) -> None:
    """
    GIVEN a paginated command
    WHEN --help is shown
    THEN --limit and --offset are documented with their defaults
    """
    help_text = run("items --help").stdout
    assert "--limit <n>" in help_text
    assert "--offset <n>" in help_text
    assert "default: 50" in help_text


def test_unpaginated_command_rejects_page_flags(run: Any) -> None:
    """
    GIVEN a command without paginate=True
    WHEN --offset is passed
    THEN it is an unknown flag, exit code 2
    """
    result = run("plain --offset 1")
    assert result.exit_code == 2
    assert "unknown flag --offset" in result.stdout
