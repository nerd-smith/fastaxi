"""Extras for a result: fastaxi's defaults, the decorator's, and a returned Response."""

import asyncio

from pydantic import BaseModel

from fastaxi import AXI, Command, Response


class Todo(BaseModel):
    id: int
    title: str


TODOS = [Todo(id=1, title="a"), Todo(id=2, title="b")]


def make_app() -> AXI:
    todo_axi = AXI("todo-axi")

    @todo_axi.command(
        name="list",
        next_steps=["{bin} view <id>"],
        empty="nothing to do",
    )
    def list_todos(
        owner: str | None = None,
        limit: int = 1,
    ) -> tuple[list[Todo], Response]:
        """List.

        Args:
            owner: Owner.
            limit: Limit.
        """
        rows = [] if owner == "nobody" else TODOS
        if owner == "nobody":
            return rows, Response(
                summary={"overdue": 0},
                empty=f"{owner} has no todos",
                next_steps=["{bin} list"],
            )
        return rows[:limit], Response(total=len(rows), summary={"overdue": 1})

    @todo_axi.command(name="plain", next_steps=["{bin} view <id>"])
    def plain(limit: int = 1) -> list[Todo]:
        """Plain list.

        Args:
            limit: Limit.
        """
        return TODOS[:limit]

    @todo_axi.home(next_steps=["{bin} list"])
    def home() -> tuple[dict[str, object], Response]:
        """Home."""
        return {"open": 2}, Response(summary={"closed": 5})

    return todo_axi


def test_without_a_response_fastaxi_works_out_the_extras() -> None:
    """
    GIVEN a command that returns only its data
    WHEN it is run
    THEN the count is the number of items returned
    AND the next steps come from the decorator
    """
    r = make_app().invoke("plain")
    assert r.stdout == "id,title\n1,a\n"
    assert r.stderr == "count: 1 of 1 total\nhelp[1]: todo-axi view <id>\n"


def test_response_fields_replace_the_defaults() -> None:
    """
    GIVEN a command that returns its data and a Response with a total and a
        summary
    WHEN it is run
    THEN the Response's total and summary are shown
    AND the decorator's next steps still apply, since the Response sets none
    """
    r = make_app().invoke("list")
    assert r.stdout == "id,title\n1,a\n"
    assert r.stderr == (
        "count: 1 of 2 total\noverdue: 1\nhelp[1]: todo-axi view <id>\n"
    )


def test_response_on_an_empty_list() -> None:
    """
    GIVEN a command that returns an empty list with a Response that sets the
        empty message and next steps
    WHEN it is run
    THEN the Response's message and next steps replace the decorator's
    """
    r = make_app().invoke("list --owner nobody")
    assert r.stdout == (
        "result: nobody has no todos\noverdue: 0\nhelp[1]: todo-axi list\n"
    )


def test_response_on_a_single_value_and_the_home_view() -> None:
    """
    GIVEN a home view that returns a dict and a Response with a summary
    WHEN the app runs with no arguments
    THEN the summary is added beside the dict's keys, with the decorator's
        next steps
    """
    assert (
        make_app()
        .invoke([])
        .stdout.endswith(
            "open: 2\nclosed: 5\nhelp[1]: todo-axi list\n",
        )
    )


def test_tuple_annotation_is_planned_from_the_data() -> None:
    """
    GIVEN a command annotated as returning tuple[list[Todo], Response]
    WHEN its output is planned
    THEN it is planned as list[Todo]: CSV, with Todo's fields
    """
    command = make_app().children["list"]
    assert isinstance(command, Command)
    plan = command.plan
    assert (plan.shape, plan.format, plan.fields) == (
        "list",
        "csv",
        ["id", "title"],
    )


def test_tools_and_async_commands_use_the_response_too() -> None:
    """
    GIVEN an async command that returns an empty list and a Response
    WHEN it is run from the CLI and as a tool
    THEN both show the Response's empty message
    """
    test_axi = AXI("test-axi")

    @test_axi.command(empty="no jobs")
    async def jobs() -> tuple[list[Todo], Response]:
        """Jobs."""
        await asyncio.sleep(0)
        return [], Response(empty="no jobs queued")

    assert test_axi.invoke("jobs").stdout == "result: no jobs queued\n"
    assert test_axi.tool()("jobs") == "result: no jobs queued"


def test_an_ordinary_pair_is_not_mistaken_for_a_response() -> None:
    """
    GIVEN a command that returns a plain 2-tuple of values
    WHEN it is run
    THEN the tuple is shown as data
    """
    test_axi = AXI("test-axi")

    @test_axi.command()
    def pair() -> tuple[int, int]:
        """Pair."""
        return 1, 2

    assert (
        test_axi.invoke("pair").stdout == "count: 2 of 2 total\nitems[2]: 1,2\n"
    )
