"""Output-plan inference from return types."""

from typing import Annotated, Any

import pytest
from pydantic import BaseModel

from fastaxi import Default, DefinitionError, Truncate
from fastaxi.schema import OutputPlan, build_plan, plural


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
    p = plan(list[Flat])
    assert p.defaults == ["user_id", "name", "state", "created"]
    assert (p.shape, p.format, p.csv_ok, p.items_key) == ("list", "csv", True, "flats")


def test_nested_models_render_as_toon_and_allow_dotted_fields():
    p = plan(list[Nested])
    assert (p.shape, p.format, p.csv_ok) == ("list", "toon", False)
    assert p.truncate == {"body": 10}
    assert p.resolve_fields("id,author.login") == ["id", "author.login"]
    assert p.resolve_fields("all") == ["id", "title", "author", "body"]


def test_explicit_default_markers_win():
    class M(BaseModel):
        a: int
        b: Annotated[int, Default]
        c: Annotated[int, Default]

    assert plan(list[M]).defaults == ["b", "c"]
    assert plan(list[M], default_fields=["a"]).defaults == ["a"]


def test_more_than_four_defaults_is_a_definition_error():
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
    assert plan(list[Flat], response_format="toon").format == "toon"
    assert plan(list[Flat], app_format="toon").format == "toon"
    assert plan(list[Nested], app_format="csv").format == "toon"  # app default can't force CSV
    assert plan(list[Flat], is_home=True).format == "toon"
    with pytest.raises(DefinitionError, match="csv"):
        plan(list[Nested], response_format="csv")
    with pytest.raises(DefinitionError):
        plan(list[Flat], response_format="json")


def test_single_model_and_untyped_returns():
    assert plan(Nested).shape == "object"
    assert plan(dict).shape == "any"
    with pytest.raises(DefinitionError, match="default_fields"):
        plan(Nested, default_fields=["id"])


@pytest.mark.parametrize(
    ("name", "expected"),
    [("Todo", "todos"), ("Category", "categories"), ("Key", "keys"), ("Box", "boxes"), ("PullRequest", "pull_requests")],
)
def test_plural(name: str, expected: str) -> None:
    assert plural(name) == expected
