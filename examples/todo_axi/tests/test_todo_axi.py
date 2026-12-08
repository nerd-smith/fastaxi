"""End-to-end: the todo-axi example, as an agent would use it, and its committed skill."""

from collections.abc import Callable, Iterator
from datetime import date
from pathlib import Path

import pytest
from fastaxi import Result

EXAMPLE_ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def run() -> Iterator[Callable[..., Result]]:
    from todo_axi.cli import app, get_today

    # Dependency injection in action: the home view's clock is overridden
    # for a deterministic "today", instead of monkeypatching the store.
    app.dependency_overrides[get_today] = lambda: date(2026, 11, 25)
    yield app.invoke
    app.dependency_overrides.pop(get_today, None)


def test_home_is_content_first(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example with three open todos, one overdue
    WHEN it runs with no arguments
    THEN it shows the tool, its description, the open todos with an overdue
        count, and next steps
    """
    r = run([])
    assert r.exit_code == 0
    # Bin path varies between editable and standalone installs
    assert "description: Track todos for the current project\n" in r.stdout
    assert "count: 3 of 3 total\n" in r.stdout
    assert "overdue: 1\n" in r.stdout
    assert "todos[3]{id,title,status,due}:\n" in r.stdout
    assert "41,Fix login redirect,open,2026-11-24\n" in r.stdout
    assert '"Write docs, examples",open,2026-12-01\n' in r.stdout
    assert "45,Upgrade pydantic,open,null\n" in r.stdout
    assert (
        "help[2]: todo-axi view <id>,todo-axi add --title <title>\n" in r.stdout
    )


def test_list_is_csv_with_metadata_on_stderr(
    run: Callable[..., Result],
) -> None:
    """
    GIVEN the todo-axi example
    WHEN todos are listed for one assignee with chosen fields
    THEN the rows are CSV on stdout, and the count and next steps go to stderr
    """
    r = run("list --assignee alice --fields id,title,due")
    assert r.exit_code == 0
    assert (
        r.stdout
        == "id,title,due\n41,Fix login redirect,2026-11-24\n45,Upgrade pydantic,\n"
    )
    assert r.stderr == "count: 2 of 2 total\nhelp[1]: todo-axi view <id>\n"


def test_list_format_override_and_limit(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example
    WHEN todos are listed with --format toon --limit 1
    THEN one of the 3 open todos is shown as TOON, with nothing on stderr
    """
    r = run("list --format toon --limit 1")
    assert r.stdout.startswith(
        "count: 1 of 3 total\ntodos[1]{id,title,status,due}:\n  41,",
    )
    assert r.stderr == ""


def test_list_alias_and_all_fields(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example
    WHEN todos are listed with the -a alias, a status and --fields all
    THEN every field of the matching todo is shown
    """
    r = run("list -a bob --status done --fields all")
    assert (
        r.stdout
        == "id,title,status,due,assignee,priority\n40,Set up CI,done,,bob,3\n"
    )


def test_empty_state(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example
    WHEN todos are listed for an assignee who has none
    THEN it succeeds and says no open todos are assigned to them
    """
    r = run("list --assignee carol")
    assert (r.exit_code, r.stdout) == (
        0,
        "result: no open todos assigned to carol\n",
    )


def test_detail_truncates_with_hint(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example with a todo that has a long body and comments
    WHEN the todo is viewed, with and without --full
    THEN the body is cut, ending in how much was kept, with a hint to rerun
        with --full, and comments form a table
    AND with --full the whole body is shown, with no count or hint
    """
    r = run("view 42")
    assert 'explaining when CSV is ch\u2026 (200 of 347 chars)"\n' in r.stdout
    assert r.stdout.endswith("help[1]: todo-axi view 42 --full\n")
    assert (
        '  bob,"2026-11-20T14:02:00Z",Started on the quickstart\n' in r.stdout
    )

    full = run("view 42 --full")
    assert "chars)" not in full.stdout and "help" not in full.stdout


def test_close_is_idempotent(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example with an open todo
    WHEN the todo is closed twice
    THEN the first call closes it and the second succeeds, saying it was already
        closed
    """
    r = run("close 45")
    assert r.exit_code == 0 and "result: closed\nid: 45\n" in r.stdout

    again = run("close 45")
    assert (again.exit_code, again.stdout) == (
        0,
        "result: already closed\nid: 45\n",
    )


def test_not_found_error(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example
    WHEN a todo that does not exist is viewed
    THEN it exits 1 with an error and suggests listing todos
    """
    r = run("view 99")
    assert (r.exit_code, r.stdout) == (
        1,
        "error: todo 99 not found\nhelp[1]: todo-axi list\n",
    )


def test_add_with_model_flags(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example, whose add command takes a pydantic model
    WHEN add is called with the model's fields as flags, with a value out of
        range, or without a required flag
    THEN valid flags create the todo
    AND bad or missing values exit 2 with an error naming the flag
    """
    r = run('add --title "Ship v1" --due 2026-12-15')
    assert r.exit_code == 0
    assert "title: Ship v1\n" in r.stdout and "due: 2026-12-15\n" in r.stdout

    bad = run("add --title x --priority 9")
    assert bad.exit_code == 2
    assert bad.stdout == (
        "error: invalid value for --priority\nhint: Input should be less than or equal to 5 (got 9)\n"
    )
    missing = run("add --due 2026-01-01")
    assert missing.exit_code == 2
    assert "error: missing required flag --title" in missing.stdout


def test_unknown_flag(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example
    WHEN todos are listed with a misspelled flag
    THEN it exits 2, suggesting the closest flag and listing the valid ones
    """
    r = run("list --state done")
    assert r.exit_code == 2
    assert r.stdout == (
        "error: unknown flag --state\n"
        "hint: did you mean --status?\n"
        'flags[5]: "--status","--assignee","--limit","--fields","--format"\n'
    )


def test_invalid_enum_and_unknown_field(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example
    WHEN todos are listed with an invalid status or a misspelled field
    THEN it exits 2, listing the allowed statuses or suggesting the closest
        field
    """
    r = run("list --status nope")
    assert (
        r.exit_code == 2 and "expected one of open, done (got nope)" in r.stdout
    )
    f = run("list --fields id,titel")
    assert f.exit_code == 2
    assert (
        "error: unknown field titel\nhint: did you mean title?\nfields[6]: id,title,status,due,assignee,priority\n"
        in f.stdout
    )


def test_unknown_command(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example
    WHEN a misspelled command is run
    THEN it exits 2, suggesting the closest command and listing all commands
    """
    r = run("lst")
    assert r.exit_code == 2
    assert r.stdout == (
        "error: unknown command lst\nhint: did you mean list?\ncommands[5]: list,view,add,close,setup\n"
    )


def test_version_and_help(run: Callable[..., Result]) -> None:
    """
    GIVEN the todo-axi example
    WHEN --version, -v, list --help and --help are run
    THEN the version is printed
    AND help shows flags with defaults and aliases, the available fields,
        examples and command summaries
    """
    assert run("--version").stdout == "0.1.0\n"
    assert run("-v").stdout == "0.1.0\n"
    h = run("list --help")
    assert h.exit_code == 0
    assert (
        "  --status <open|done>       Filter by status (default: open)\n"
        in h.stdout
    )
    assert "  --assignee, -a <assignee>  Filter by assignee login\n" in h.stdout
    assert (
        "available fields: id,title,status,due,assignee,priority\n" in h.stdout
    )
    assert "  todo-axi list --status done\n" in h.stdout
    top = run("--help")
    assert "  close  Mark a todo done. Safe to repeat.\n" in top.stdout


def test_example_skill_is_up_to_date() -> None:
    """
    GIVEN the committed SKILL.md in this example's directory
    WHEN the example's skill is rendered
    THEN it matches the committed file
    """
    from todo_axi.cli import app

    assert (EXAMPLE_ROOT / "SKILL.md").read_text("utf-8") == app.render_skill()


def test_skill_render() -> None:
    """
    GIVEN the todo-axi example
    WHEN its skill is rendered
    THEN it has generated frontmatter and a section for list, but none for setup
    """
    from todo_axi.cli import app

    text = app.render_skill()
    assert text.startswith('---\nname: todo-axi\ndescription: "Track todos')
    assert "### todo-axi list\n" in text and "### todo-axi setup" not in text
