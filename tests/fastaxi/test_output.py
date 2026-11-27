"""Output-plan inference from return types."""

from typing import Annotated, Any

import pytest
from pydantic import BaseModel

from fastaxi import Default, DefinitionError, Truncate
from fastaxi.output import OutputPlan, build_plan, plural


class Flat(BaseModel):
    note: str = ""
    user_id: int
    name: str
    state: str
    created: str
    extra: int | None = None


class Author(BaseModel):
    login: str


class Nested(BaseModel):
    id: int
    title: str
    author: Author
    body: Annotated[str, Truncate(10)] = ""


def plan(rt: object, **kw: Any) -> OutputPlan:
    return build_plan(rt, where="test", **kw)


def test_infers_id_name_status_then_required_in_declaration_order():
    """
    GIVEN a list of records without Default markers
    WHEN its output is planned
    THEN the id, name and status fields are picked first, then required fields,
        in declaration order
    AND records of plain values are shown as CSV under a plural key ("flats")
    """
    p = plan(list[Flat])
    assert p.defaults == ["user_id", "name", "state", "created"]
    assert (p.shape, p.format, p.csv_ok, p.items_key) == (
        "list",
        "csv",
        True,
        "flats",
    )


def test_nested_models_render_as_toon_and_allow_dotted_fields():
    """
    GIVEN a list of records with a nested record and a Truncate field
    WHEN its output is planned
    THEN it is shown as TOON rather than CSV, with the field truncated
    AND --fields accepts dotted paths into the nested record, and "all"
    """
    p = plan(list[Nested])
    assert (p.shape, p.format, p.csv_ok) == ("list", "toon", False)
    assert p.truncate == {"body": 10}
    assert p.resolve_fields("id,author.login") == ["id", "author.login"]
    assert p.resolve_fields("all") == ["id", "title", "author", "body"]


def test_explicit_default_markers_win():
    """
    GIVEN a record with fields marked Default
    WHEN its output is planned
    THEN the marked fields are the defaults, unless default_fields overrides
        them
    """

    class M(BaseModel):
        a: int
        b: Annotated[int, Default]
        c: Annotated[int, Default]

    assert plan(list[M]).defaults == ["b", "c"]
    assert plan(list[M], default_fields=["a"]).defaults == ["a"]


def test_more_than_four_defaults_is_a_definition_error():
    """
    GIVEN a record with five fields marked Default
    WHEN its output is planned
    THEN it raises DefinitionError, unless max_default_fields allows five
    """

    class M(BaseModel):
        a: Annotated[int, Default]
        b: Annotated[int, Default]
        c: Annotated[int, Default]
        d: Annotated[int, Default]
        e: Annotated[int, Default]

    with pytest.raises(DefinitionError, match="at most 4"):
        plan(list[M])
    assert len(plan(list[M], max_default_fields=5).defaults) == 5


def test_format_precedence():
    """
    GIVEN commands with their own response_format, an app-wide format, or
        neither
    WHEN their output format is decided
    THEN the command's format wins, then the app's, then the one inferred from
        the return type
    AND the app format cannot force CSV onto nested records, and the home view
        is always TOON
    AND CSV for nested records, or an unknown format, raises DefinitionError
    """
    assert plan(list[Flat], response_format="toon").format == "toon"
    assert plan(list[Flat], app_format="toon").format == "toon"
    assert (
        plan(list[Nested], app_format="csv").format == "toon"
    )  # app default can't force CSV
    assert plan(list[Flat], is_home=True).format == "toon"
    with pytest.raises(DefinitionError, match="csv"):
        plan(list[Nested], response_format="csv")
    with pytest.raises(DefinitionError):
        plan(list[Flat], response_format="json")


def test_single_model_and_untyped_returns():
    """
    GIVEN a command returning one record, or a plain dict
    WHEN its output is planned
    THEN the shape is "object" or "any"
    AND default_fields on a command that does not return a list raises
        DefinitionError
    """
    assert plan(Nested).shape == "object"
    assert plan(dict).shape == "any"
    with pytest.raises(DefinitionError, match="default_fields"):
        plan(Nested, default_fields=["id"])


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Todo", "todos"),
        ("Category", "categories"),
        ("Key", "keys"),
        ("Box", "boxes"),
        ("PullRequest", "pull_requests"),
    ],
)
def test_plural(name: str, expected: str) -> None:
    """
    GIVEN a record class name
    WHEN it is made plural for the list key
    THEN it is snake_case with the right English plural ending
    """
    assert plural(name) == expected
