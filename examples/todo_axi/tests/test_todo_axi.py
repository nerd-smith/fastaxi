"""The example's commands, tested as the plain functions they are."""

from datetime import date
from pathlib import Path

import pytest
from fastaxi import AxiError
from pydantic import ValidationError

from todo_axi import store
from todo_axi.cli import add, close, home, list_todos, todo_axi, view
from todo_axi.models import NewTodo, Status

EXAMPLE_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def reset_store() -> None:
    """
    GIVEN the example's in-memory store, which commands mutate
    WHEN any test runs
    THEN it starts from the seed todos, so test order does not matter
    """
    store.reset()


def test_home_counts_what_is_overdue() -> None:
    """
    GIVEN three open todos, one of which was due before 2026-11-25
    WHEN the home view runs with that date injected
    THEN it returns the open todos and reports the overdue count
    """
    todos, response = home(today=date(2026, 11, 25))
    assert [todo.id for todo in todos] == [41, 42, 45]
    assert response.total == 3
    assert response.summary["overdue"] == 1


def test_list_filters_by_assignee() -> None:
    """
    GIVEN todos assigned to alice, bob and nobody
    WHEN the list command filters by assignee
    THEN it returns only alice's open todos, and counts them all
    """
    todos, response = list_todos(assignee="alice")
    assert [todo.id for todo in todos] == [41, 45]
    assert response.total == 2


def test_list_filters_by_status() -> None:
    """
    GIVEN open and done todos
    WHEN the list command asks for done todos
    THEN it returns only the done one, whichever assignee it belongs to
    """
    todos, _ = list_todos(status=Status.done)
    assert [(todo.id, todo.title) for todo in todos] == [(40, "Set up CI")]


def test_the_limit_applies_to_the_rows_not_the_count() -> None:
    """
    GIVEN three open todos
    WHEN the list command is limited to one row
    THEN it returns the first todo, while the total still says three
    """
    todos, response = list_todos(limit=1)
    assert [todo.id for todo in todos] == [41]
    assert response.total == 3


def test_an_empty_list_says_what_is_missing() -> None:
    """
    GIVEN an assignee who has no open todos
    WHEN the list command filters by that assignee
    THEN it returns nothing, and says so in as many words
    """
    todos, response = list_todos(assignee="carol")
    assert todos == []
    assert response.empty == "no open todos assigned to carol"


def test_view_returns_the_detail_with_its_comments() -> None:
    """
    GIVEN a todo with a long body and two comments
    WHEN the view command is called for it
    THEN it returns the whole body and the comments in order
    """
    todo = view(42)
    assert todo.title == "Write docs, examples"
    assert len(todo.body) == 347
    assert [comment.author for comment in todo.comments] == ["bob", "alice"]


def test_viewing_a_missing_todo_raises() -> None:
    """
    GIVEN no todo with id 99
    WHEN the view command is called for it
    THEN it raises an AxiError naming the id and suggesting the list command
    """
    with pytest.raises(AxiError) as caught:
        view(99)
    assert caught.value.message == "todo 99 not found"
    assert caught.value.help == ["todo-axi list"]
    assert caught.value.code == 1


def test_add_creates_an_open_todo() -> None:
    """
    GIVEN a valid NewTodo
    WHEN the add command is called with it
    THEN it returns the new todo, open and stored under its new id
    """
    todo = add(NewTodo(title="Ship v1", due=date(2026, 12, 15)))
    assert todo.id == 46
    assert todo.status is Status.open
    assert store.get(46) == todo


def test_add_validates_its_model() -> None:
    """
    GIVEN a NewTodo with a bounded priority and a required title
    WHEN it is built with a priority out of range, or without a title
    THEN pydantic rejects it before the command ever runs
    """
    with pytest.raises(ValidationError):
        NewTodo(title="Ship v1", priority=9)
    with pytest.raises(ValidationError):
        NewTodo.model_validate({})


def test_close_is_idempotent() -> None:
    """
    GIVEN an open todo
    WHEN the close command is called twice for it
    THEN the first call closes it and the second says it was already closed
    """
    assert close(45).result == "closed"
    assert close(45).result == "already closed"
    closed = store.get(45)
    assert closed is not None
    assert closed.status is Status.done


def test_closing_a_missing_todo_raises() -> None:
    """
    GIVEN no todo with id 99
    WHEN the close command is called for it
    THEN it raises an AxiError rather than creating one
    """
    with pytest.raises(AxiError, match="todo 99 not found"):
        close(99)


def test_docstrings_match_the_signatures() -> None:
    """
    GIVEN the example's commands
    WHEN their docstrings are checked against their signatures
    THEN nothing has drifted and no parameter is undocumented
    """
    assert todo_axi.check() == ([], [])


def test_example_skill_is_up_to_date() -> None:
    """
    GIVEN the committed SKILL.md in this example's directory
    WHEN the example's skill is rendered
    THEN it matches the committed file
    """
    assert (EXAMPLE_ROOT / "SKILL.md").read_text(
        "utf-8",
    ) == todo_axi.render_skill()


def test_skill_render() -> None:
    """
    GIVEN the todo-axi example
    WHEN its skill is rendered
    THEN it has generated frontmatter and a section for list, but none for setup
    """
    text = todo_axi.render_skill()
    assert text.startswith('---\nname: todo-axi\ndescription: "Track todos')
    assert "### todo-axi list\n" in text and "### todo-axi setup" not in text
