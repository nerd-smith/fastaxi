"""Commands return plain data: models, dataclasses, TypedDicts, NamedTuples, plain classes."""

import asyncio
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, NamedTuple, TypedDict

import pytest
from pydantic import BaseModel

from fastaxi import AXI, Default, Truncate, response


@dataclass
class Book:
    id: Annotated[int, Default]
    title: Annotated[str, Default]
    published: date
    blurb: Annotated[str, Truncate(10)] = ""


class Pair(NamedTuple):
    key: str
    value: int = 0


class Row(TypedDict):
    id: int
    name: str


class Plain:
    id: Annotated[int, Default]
    name: Annotated[str, Default]
    notes: str

    def __init__(self, id: int, name: str, notes: str = "") -> None:
        self.id, self.name, self.notes = id, name, notes
        self._cache = "not shown"


BOOKS = [
    Book(1, "Dune", date(1965, 8, 1), "A desert planet and a spice"),
    Book(2, "Emma", date(1815, 12, 23)),
]


def make_app() -> AXI:
    app = AXI("lib")

    @app.command(name="books")
    def books() -> list[Book]:
        """Books."""
        return BOOKS

    @app.command()
    def book(id: int) -> Book:
        """One book.

        Args:
            id: Book id.
        """
        return BOOKS[id - 1]

    @app.command()
    def pairs() -> list[Pair]:
        """Pairs."""
        return [Pair("a", 1), Pair("b")]

    @app.command()
    def rows() -> list[Row]:
        """Rows."""
        return [{"id": 1, "name": "x"}]

    @app.command()
    def plain() -> list[Plain]:
        """Plain objects."""
        return [Plain(1, "p", "hidden by default")]

    @app.command()
    def untyped():
        """No annotation."""
        return [Book(3, "Ulysses", date(1922, 2, 2))]

    return app


@pytest.fixture
def run() -> Any:
    return make_app().invoke


def test_dataclass_list_and_detail(run: Any) -> None:
    r = run("books")
    assert r.stdout == "id,title\n1,Dune\n2,Emma\n"
    assert r.stderr == "count: 2 of 2 total\n"
    detail = run("book 1").stdout
    assert detail.startswith("id: 1\ntitle: Dune\npublished: 1965-08-01\nblurb: A desert p…\n")
    assert "blurb_truncated: 10 of 27 chars" in detail
    assert run("books --fields all").stdout.splitlines()[0] == "id,title,published,blurb"


def test_namedtuple_typeddict_and_plain_class(run: Any) -> None:
    assert run("pairs").stdout == "key\na\nb\n"  # value has a default, so it is not shown by default
    assert run("pairs --fields all").stdout == "key,value\na,1\nb,0\n"
    assert run("rows").stdout == "id,name\n1,x\n"
    assert run("plain").stdout == "id,name\n1,p\n"
    everything = run("plain --fields all").stdout
    assert everything == "id,name,notes\n1,p,hidden by default\n"  # private attributes never shown


def test_unannotated_lists_show_everything_as_toon(run: Any) -> None:
    assert run("untyped").stdout == (
        "count: 1 of 1 total\nbooks[1]{id,title,published,blurb}:\n  3,Ulysses,1922-02-02,\"\"\n"
    )


def test_response_helpers_and_decorator_extras() -> None:
    app = AXI("todo")

    class Todo(BaseModel):
        id: int
        title: str

    @app.command(name="list", next_steps=["{bin} view <id>"], empty="nothing to do")
    def list_todos(owner: str | None = None, limit: int = 1) -> list[Todo]:
        """List.

        Args:
            owner: Owner.
            limit: Limit.
        """
        rows = [Todo(id=1, title="a"), Todo(id=2, title="b")] if owner != "nobody" else []
        response.total(len(rows))
        response.summary(overdue=1)
        if owner == "nobody":
            response.empty(f"{owner} has no todos")
            response.next_steps("{bin} list")
        return rows[:limit]

    @app.home(next_steps=["{bin} list"])
    def home() -> dict[str, object]:
        """Home."""
        return {"open": 2}

    run = app.invoke
    r = run("list")
    assert r.stdout == "id,title\n1,a\n"
    assert r.stderr == "count: 1 of 2 total\noverdue: 1\nhelp[1]: todo view <id>\n"
    # empty: the decorator's steps are dropped (nothing to view), steps added at run time stay
    assert run("list --owner nobody").stdout == "result: nobody has no todos\noverdue: 1\nhelp[1]: todo list\n"
    assert run([]).stdout.endswith("open: 2\nhelp[1]: todo list\n")

    tools = {t.__name__: t for t in app.tools()}
    assert tools["todo_list"]().endswith("count: 1 of 2 total\noverdue: 1\nhelp[1]: todo view <id>")


def test_static_empty_message_and_async_command() -> None:
    app = AXI("svc")

    @app.command(empty="no jobs queued")
    async def jobs() -> list[Pair]:
        """Jobs."""
        await asyncio.sleep(0)
        response.total(0)
        return []

    assert app.invoke("jobs").stdout == "result: no jobs queued\n"
    tool = app.tools()[0]
    assert asyncio.run(tool()) == "result: no jobs queued"


def test_helpers_outside_a_command_fail_clearly() -> None:
    with pytest.raises(RuntimeError, match="only be called while a command is running"):
        response.total(3)
