"""Commands return plain data: models, dataclasses, TypedDicts, NamedTuples, plain classes."""

from dataclasses import dataclass
from datetime import date
from typing import Annotated, Any, NamedTuple, TypedDict

import pytest

from fastaxi import AXI, Default, Truncate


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
    lib_axi = AXI("lib-axi")

    @lib_axi.command(name="books")
    def books() -> list[Book]:
        """Books."""
        return BOOKS

    @lib_axi.command()
    def book(id: int) -> Book:
        """One book.

        Args:
            id: Book id.
        """
        return BOOKS[id - 1]

    @lib_axi.command()
    def pairs() -> list[Pair]:
        """Pairs."""
        return [Pair("a", 1), Pair("b")]

    @lib_axi.command()
    def rows() -> list[Row]:
        """Rows."""
        return [{"id": 1, "name": "x"}]

    @lib_axi.command()
    def plain() -> list[Plain]:
        """Plain objects."""
        return [Plain(1, "p", "hidden by default")]

    @lib_axi.command()
    def untyped():
        """No annotation."""
        return [Book(3, "Ulysses", date(1922, 2, 2))]

    return lib_axi


@pytest.fixture
def run() -> Any:
    return make_app().invoke


def test_dataclass_list_and_detail(run: Any) -> None:
    """
    GIVEN a command returning dataclasses with Default and Truncate fields
    WHEN the list, one item, and the list with --fields all are shown
    THEN the list is CSV with the default columns and its count on stderr
    AND the item is TOON, with the long field cut and ending in how much was
        kept
    AND --fields all shows every column
    """
    r = run("books")
    assert r.stdout == "id,title\n1,Dune\n2,Emma\n"
    assert r.stderr == "count: 2 of 2 total\n"
    detail = run("book 1").stdout
    assert detail.startswith(
        "id: 1\ntitle: Dune\npublished: 1965-08-01\n"
        "blurb: A desert p… (10 of 27 chars)\n",
    )
    assert "_truncated" not in detail
    assert (
        run("books --fields all").stdout.splitlines()[0]
        == "id,title,published,blurb"
    )


def test_namedtuple_typeddict_and_plain_class(run: Any) -> None:
    """
    GIVEN commands returning NamedTuples, TypedDicts and plain annotated classes
    WHEN they are listed, with and without --fields all
    THEN each shows its fields as CSV columns, required fields by default
    AND private attributes of plain objects are never shown
    """
    assert (
        run("pairs").stdout == "key\na\nb\n"
    )  # value has a default, so it is not shown by default
    assert run("pairs --fields all").stdout == "key,value\na,1\nb,0\n"
    assert run("rows").stdout == "id,name\n1,x\n"
    assert run("plain").stdout == "id,name\n1,p\n"
    everything = run("plain --fields all").stdout
    assert (
        everything == "id,name,notes\n1,p,hidden by default\n"
    )  # private attributes never shown


def test_unannotated_lists_show_everything_as_toon(run: Any) -> None:
    """
    GIVEN a command with no return annotation that returns a list of records
    WHEN it is run
    THEN every field is shown, as TOON
    """
    assert run("untyped").stdout == (
        'count: 1 of 1 total\nbooks[1]{id,title,published,blurb}:\n  3,Ulysses,1922-02-02,""\n'
    )
