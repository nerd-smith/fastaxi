"""Parser, docs, error boundary and entry-point behaviour on small purpose-built apps."""

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel, Field

from fastaxi import AXI, Arg, DefinitionError, Flag, Result

SRC = str(Path(__file__).resolve().parents[2] / "src")


def make_app() -> AXI:
    test_axi = AXI("test-axi", description="test tool", version="1.2.3")

    @test_axi.command()
    def echo(
        words: list[str],
        upper: bool = False,
        color: bool = True,
        level: Literal["low", "high"] = "low",
        n: Annotated[int, Field(ge=-10)] = 0,
    ) -> dict[str, object]:
        """Echo words.

        Args:
            words: Words to echo.
            upper: Uppercase output.
            color: Use color.
            level: Level.
            n: A number.
        """
        text = " ".join(words)
        return {
            "text": text.upper() if upper else text,
            "color": color,
            "level": level,
            "n": n,
        }

    @test_axi.command()
    def boom() -> dict[str, object]:
        """Always fails."""
        raise RuntimeError("secret internal detail")

    @test_axi.command()
    async def later(x: int) -> dict[str, object]:
        """Async command.

        Args:
            x: Input.
        """
        return {"x": x * 2}

    sub = test_axi.group("repo", help="Repository commands")

    @sub.command(name="ls")
    def repo_ls() -> list[dict[str, object]]:
        """List repos."""
        return []

    return test_axi


@pytest.fixture
def run() -> Callable[..., Result]:
    return make_app().invoke


def test_positional_list_bools_and_separator(
    run: Callable[..., Result],
) -> None:
    """
    GIVEN a command with a list argument, bool flags and a number flag
    WHEN it is called with words, --upper, --no-color and a negative number
    THEN the words are joined, the bools are set and -5 is read as a value
    AND anything after -- is treated as a positional argument
    AND --upper=false turns the flag off
    """
    r = run(
        [
            "echo",
            "a",
            "b",
            "--upper",
            "--no-color",
            "--level",
            "high",
            "--n",
            "-5",
        ],
    )
    assert r.exit_code == 0
    assert r.stdout == "text: A B\ncolor: false\nlevel: high\nn: -5\n"
    r = run(["echo", "--", "--not-a-flag"])
    assert r.stdout.startswith(
        'text: "--not-a-flag"',
    )  # TOON quotes leading hyphens
    r = run(["echo", "x", "--upper=false"])
    assert "text: x" in r.stdout


def test_value_errors(run: Callable[..., Result]) -> None:
    """
    GIVEN a command with a required list argument and a number flag limited to
        >= -10
    WHEN the flag has no value, the value is out of range, or the argument is
        missing
    THEN each call exits 2 with an error naming the flag or argument
    """
    r = run("echo x --n")
    assert (r.exit_code, r.stdout.splitlines()[0]) == (
        2,
        "error: flag --n requires a value",
    )
    r = run("echo x --n -20")
    assert r.exit_code == 2 and "greater than or equal to -10" in r.stdout
    r = run("echo")
    assert (
        r.stdout.splitlines()[0] == "error: missing required argument <words>"
    )


def test_internal_errors_are_structured_and_do_not_leak(
    run: Callable[..., Result],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    GIVEN a command that raises an unexpected exception
    WHEN it is run
    THEN it exits 1 with a generic "internal error" message that hides the
        exception text
    AND with AXI_DEBUG=1 the traceback is printed to stderr
    """
    r = run("boom")
    assert r.exit_code == 1
    assert "secret" not in r.stdout + r.stderr
    assert r.stdout.startswith("error: internal error (RuntimeError)\n")
    monkeypatch.setenv("AXI_DEBUG", "1")
    assert "secret internal detail" in run("boom").stderr


def test_async_commands_and_groups(run: Callable[..., Result]) -> None:
    """
    GIVEN an app with an async command and a "repo" group containing "ls"
    WHEN the async command, the group's command and the group itself are run
    THEN the async result is printed and the empty list says "no items found"
    AND the group lists its commands, and an unknown subcommand exits 2
    """
    assert run("later 21").stdout == "x: 42\n"
    assert run("repo ls").stdout == "result: no items found\n"
    assert "ls  List repos." in run("repo").stdout
    assert run("repo nope").exit_code == 2


def test_no_home_shows_help_and_flags_before_command_are_rejected(
    run: Callable[..., Result],
) -> None:
    """
    GIVEN an app without a home view
    WHEN it runs with no arguments, or with a misspelled flag before any command
    THEN it prints its help, or exits 2 suggesting --version
    """
    r = run([])
    assert r.exit_code == 0 and r.stdout.startswith("test-axi - test tool\n")
    r = run("--verison")
    assert r.exit_code == 2 and "did you mean --version?" in r.stdout


def test_docstring_styles():
    """
    GIVEN functions documented in NumPy and in Sphinx style
    WHEN their docstrings are parsed
    THEN both give the same summary and parameter help
    """
    from fastaxi.help import parse_docstring

    def numpy_style(a: int):
        """Do a thing.

        Parameters
        ----------
        a : int
            The a value.
        """

    def sphinx_style(a: int):
        """Do a thing.

        :param a: The a value.
        """

    for fn in (numpy_style, sphinx_style):
        info = parse_docstring(fn)
        assert info.summary == "Do a thing."
        assert info.params == {"a": "The a value."}


def test_annotated_help_overrides_docstring():
    """
    GIVEN a parameter with help in both Arg(help=...) and the docstring
    WHEN the command's help is shown
    THEN the Arg help is used
    """
    test_axi = AXI("test-axi")

    @test_axi.command()
    def go(a: Annotated[int, Arg(help="From Arg")]) -> dict[str, object]:
        """Go.

        Args:
            a: From docstring.
        """
        return {}

    assert "<a>  From Arg" in test_axi.invoke("go --help").stdout


def test_docstring_drift_is_caught():
    """
    GIVEN a docstring that documents a parameter the function no longer has
    WHEN the app is first invoked
    THEN a DefinitionError names the stale parameter
    """
    test_axi = AXI("test-axi")

    @test_axi.command()
    def go(a: int) -> dict[str, object]:
        """Go.

        Args:
            b: Renamed long ago.
        """
        return {}

    with pytest.raises(DefinitionError, match="'b'"):
        test_axi.invoke()


def test_undocumented_params_warn_or_fail_when_strict():
    """
    GIVEN a command whose parameter has no help text
    WHEN the app is validated
    THEN it warns by default, and raises DefinitionError with strict_docs=True
    """
    for strict in (False, True):
        test_axi = AXI("test-axi", strict_docs=strict)

        @test_axi.command()
        def go(a: int) -> dict[str, object]:
            """Go."""
            return {}

        if strict:
            with pytest.raises(DefinitionError):
                test_axi.validate()
        else:
            with pytest.warns(UserWarning, match="'a' has no help"):
                test_axi.validate()


def test_definition_errors():
    """
    GIVEN an app
    WHEN a command defines a flag reserved by fastaxi (--fields) or reuses a
        command name
    THEN registration raises DefinitionError
    """
    test_axi = AXI("test-axi")

    class M(BaseModel):
        x: int

    with pytest.raises(DefinitionError, match="reserved"):

        @test_axi.command()
        def b(fields: Annotated[str, Flag()] = "") -> list[M]: ...

    with pytest.raises(DefinitionError, match="twice"):
        test_axi.command(name="c")(lambda: None)
        test_axi.command(name="c")(lambda: None)


def test_run_exits_with_the_command_status():
    """
    GIVEN the sample fixture app run as a real process
    WHEN a command fails (viewing a task that does not exist)
    THEN the process exits 1 and prints the error on stdout
    """
    tests = str(Path(__file__).resolve().parents[1])
    r = subprocess.run(
        [sys.executable, "-m", "sample_app", "view", "99"],
        check=False,
        capture_output=True,
        text=True,
        env={"PYTHONPATH": f"{SRC}:{tests}", "PATH": ""},
    )
    assert r.returncode == 1
    assert r.stdout.startswith("error: task 99 not found")
