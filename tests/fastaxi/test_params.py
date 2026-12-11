"""How parameters are named and shown on the command line."""

from fastaxi import AXI


def make_app() -> AXI:
    test_axi = AXI("test-axi")

    @test_axi.command()
    def go(
        todo_id: int,
        max_rows: int = 5,
        dry_run: bool = False,
        tag_names: list[str] | None = None,
    ) -> dict[str, object]:
        """Go.

        Args:
            todo_id: Todo.
            max_rows: Rows.
            dry_run: Dry run.
            tag_names: Tags.
        """
        return {"todo_id": todo_id, "max_rows": max_rows, "dry_run": dry_run}

    return test_axi


def test_snake_case_names_become_kebab_case_on_the_command_line() -> None:
    """
    GIVEN a command whose parameters have snake_case names
    WHEN its help is shown
    THEN flags, their value placeholders and positional arguments all use
        kebab-case, such as --max-rows <max-rows> and <todo-id>
    """
    help_text = make_app().invoke("go --help").stdout
    assert "usage: test-axi go <todo-id> [flags]\n" in help_text
    assert "  <todo-id>  Todo.\n" in help_text
    assert "  --max-rows <max-rows>        Rows (default: 5)\n" in help_text
    assert "  --dry-run                    Dry run\n" in help_text
    assert "  --tag-names <tag-names,...>  Tags\n" in help_text


def test_kebab_case_flags_are_parsed_and_named_in_errors() -> None:
    """
    GIVEN a command whose parameters have snake_case names
    WHEN it is called with kebab-case flags, or with a bad positional value
    THEN the values reach the function under their Python names
    AND errors name the positional argument in kebab-case
    """
    app = make_app()
    out = app.invoke("go 7 --max-rows 2 --dry-run").stdout
    assert out == "todo_id: 7\nmax_rows: 2\ndry_run: true\n"
    bad = app.invoke("go x")
    assert bad.exit_code == 2
    assert bad.stdout.startswith("error: invalid value for <todo-id>\n")
