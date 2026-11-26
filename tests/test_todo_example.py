"""End-to-end: the todo-axi example, as an agent would use it."""

from datetime import date

import pytest

from fastaxi.app import Invoke


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch) -> Invoke:
    from todo_axi import store
    from todo_axi.cli import app

    monkeypatch.setattr(store, "today", lambda: date(2026, 11, 25))
    return app.invoke


def test_home_is_content_first(run: Invoke) -> None:
    r = run([])
    assert r.exit_code == 0
    assert r.stdout == (
        "bin: todo-axi\n"
        "description: Track todos for the current project\n"
        "count: 3 of 3 total\n"
        "overdue: 1\n"
        "todos[3]{id,title,status,due}:\n"
        "  41,Fix login redirect,open,2026-11-24\n"
        '  42,"Write docs, examples",open,2026-12-01\n'
        "  45,Upgrade pydantic,open,null\n"
        "help[2]: todo-axi view <id>,todo-axi add --title <title>\n"
    )


def test_list_is_csv_with_metadata_on_stderr(run: Invoke) -> None:
    r = run("list --assignee alice --fields id,title,due")
    assert r.exit_code == 0
    assert r.stdout == "id,title,due\n41,Fix login redirect,2026-11-24\n45,Upgrade pydantic,\n"
    assert r.stderr == "count: 2 of 2 total\nhelp[1]: todo-axi view <id>\n"


def test_list_format_override_and_limit(run: Invoke) -> None:
    r = run("list --format toon --limit 1")
    assert r.stdout.startswith("count: 1 of 3 total\ntodos[1]{id,title,status,due}:\n  41,")
    assert r.stderr == ""


def test_list_alias_and_all_fields(run: Invoke) -> None:
    r = run("list -a bob --status done --fields all")
    assert r.stdout == "id,title,status,due,assignee,priority\n40,Set up CI,done,,bob,3\n"


def test_empty_state(run: Invoke) -> None:
    r = run("list --assignee carol")
    assert (r.exit_code, r.stdout) == (0, "result: no open todos assigned to carol\n")


def test_detail_truncates_with_hint(run: Invoke) -> None:
    r = run("view 42")
    assert "body_truncated: 200 of 347 chars\n" in r.stdout
    assert r.stdout.endswith("help[1]: todo-axi view 42 --full\n")
    assert '  bob,"2026-11-20T14:02:00Z",Started on the quickstart\n' in r.stdout

    full = run("view 42 --full")
    assert "body_truncated" not in full.stdout and "help" not in full.stdout


def test_close_is_idempotent(run: Invoke) -> None:
    assert run("close 45").stdout == "result: closed\nid: 45\n"
    again = run("close 45")
    assert (again.exit_code, again.stdout) == (0, "result: already closed\nid: 45\n")


def test_not_found_error(run: Invoke) -> None:
    r = run("view 99")
    assert (r.exit_code, r.stdout) == (1, "error: todo 99 not found\nhelp[1]: todo-axi list\n")


def test_model_parameter_flags(run: Invoke) -> None:
    r = run('add --title "Ship v1" --due 2026-12-15')
    assert r.exit_code == 0
    assert "title: Ship v1\n" in r.stdout and "due: 2026-12-15\n" in r.stdout

    bad = run("add --title x --priority 9")
    assert bad.exit_code == 2
    assert bad.stdout == (
        "error: invalid value for --priority\n"
        "hint: Input should be less than or equal to 5 (got 9)\n"
    )
    missing = run("add --due 2026-01-01")
    assert missing.exit_code == 2
    assert missing.stdout.startswith("error: missing required flag --title\n")


def test_unknown_and_renamed_flags(run: Invoke) -> None:
    r = run("list --state done")
    assert r.exit_code == 2
    assert r.stdout == (
        "error: unknown flag --state\n"
        "hint: did you mean --status?\n"
        'flags[5]: "--status","--assignee","--limit","--fields","--format"\n'
    )
    renamed = run("list --owner bob")
    assert 'hint: "--owner was renamed to --assignee"' in renamed.stdout


def test_invalid_enum_and_unknown_field(run: Invoke) -> None:
    r = run("list --status nope")
    assert r.exit_code == 2 and "expected one of open, done (got nope)" in r.stdout
    f = run("list --fields id,titel")
    assert f.exit_code == 2
    assert "error: unknown field titel\nhint: did you mean title?\n" in f.stdout


def test_unknown_command(run: Invoke) -> None:
    r = run("lst")
    assert r.exit_code == 2
    assert r.stdout == (
        "error: unknown command lst\nhint: did you mean list?\ncommands[5]: list,view,add,close,setup\n"
    )


def test_version_and_help(run: Invoke) -> None:
    assert run("--version").stdout == "0.1.0\n"
    assert run("-v").stdout == "0.1.0\n"
    h = run("list --help")
    assert h.exit_code == 0
    assert "  --status <open|done>    Filter by status (default: open)\n" in h.stdout
    assert "  --assignee, -a <login>  Filter by assignee login\n" in h.stdout
    assert "available fields: id,title,status,due,assignee,priority\n" in h.stdout
    assert "  todo-axi list --status done\n" in h.stdout
    top = run("--help")
    assert "  close  Mark a todo done. Safe to repeat.\n" in top.stdout
