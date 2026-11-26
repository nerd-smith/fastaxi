"""Parser, docs, error boundary and entry-point behaviour on small purpose-built apps."""

import subprocess
import sys
from pathlib import Path
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel, Field

from fastaxi import AXI, Arg, DefinitionError, Flag
from fastaxi.app import Invoke

SRC = str(Path(__file__).resolve().parents[1] / "src")


def make_app() -> AXI:
    app = AXI("t", description="test tool", version="1.2.3")

    @app.command()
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
        return {"text": text.upper() if upper else text, "color": color, "level": level, "n": n}

    @app.command()
    def boom() -> dict[str, object]:
        """Always fails."""
        raise RuntimeError("secret internal detail")

    @app.command()
    async def later(x: int) -> dict[str, object]:
        """Async command.

        Args:
            x: Input.
        """
        return {"x": x * 2}

    sub = app.group("repo", help="Repository commands")

    @sub.command(name="ls")
    def repo_ls() -> list[dict[str, object]]:
        """List repos."""
        return []

    return app


@pytest.fixture
def run() -> Invoke:
    return make_app().invoke


def test_positional_list_bools_and_separator(run: Invoke) -> None:
    r = run(["echo", "a", "b", "--upper", "--no-color", "--level", "high", "--n", "-5"])
    assert r.exit_code == 0
    assert r.stdout == "text: A B\ncolor: false\nlevel: high\nn: -5\n"
    r = run(["echo", "--", "--not-a-flag"])
    assert r.stdout.startswith('text: "--not-a-flag"')  # TOON quotes leading hyphens
    r = run(["echo", "x", "--upper=false"])
    assert "text: x" in r.stdout


def test_value_errors(run: Invoke) -> None:
    r = run("echo x --n")
    assert (r.exit_code, r.stdout.splitlines()[0]) == (2, "error: flag --n requires a value")
    r = run("echo x --n -20")
    assert r.exit_code == 2 and "greater than or equal to -10" in r.stdout
    r = run("echo")
    assert r.stdout.splitlines()[0] == "error: missing required argument <words>"


def test_internal_errors_are_structured_and_do_not_leak(run: Invoke, monkeypatch: pytest.MonkeyPatch) -> None:
    r = run("boom")
    assert r.exit_code == 1
    assert "secret" not in r.stdout + r.stderr
    assert r.stdout.startswith("error: internal error (RuntimeError)\n")
    monkeypatch.setenv("AXI_DEBUG", "1")
    assert "secret internal detail" in run("boom").stderr


def test_async_commands_and_groups(run: Invoke) -> None:
    assert run("later 21").stdout == "x: 42\n"
    assert run("repo ls").stdout == "result: no items found\n"
    assert "ls  List repos." in run("repo").stdout
    assert run("repo nope").exit_code == 2


def test_no_home_shows_help_and_flags_before_command_are_rejected(run: Invoke) -> None:
    r = run([])
    assert r.exit_code == 0 and r.stdout.startswith("t - test tool\n")
    r = run("--verison")
    assert r.exit_code == 2 and "did you mean --version?" in r.stdout


def test_docstring_styles():
    from fastaxi.docs import parse_docstring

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
    app = AXI("t")

    @app.command()
    def go(a: Annotated[int, Arg(help="From Arg")]) -> dict[str, object]:
        """Go.

        Args:
            a: From docstring.
        """
        return {}

    assert "<a>  From Arg" in app.invoke("go --help").stdout


def test_docstring_drift_is_caught():
    app = AXI("t")

    @app.command()
    def go(a: int) -> dict[str, object]:
        """Go.

        Args:
            b: Renamed long ago.
        """
        return {}

    with pytest.raises(DefinitionError, match="'b'"):
        app.invoke()


def test_undocumented_params_warn_or_fail_when_strict():
    for strict in (False, True):
        app = AXI("t", strict_docs=strict)

        @app.command()
        def go(a: int) -> dict[str, object]:
            """Go."""
            return {}

        if strict:
            with pytest.raises(DefinitionError):
                app.validate()
        else:
            with pytest.warns(UserWarning, match="'a' has no help"):
                app.validate()


def test_definition_errors():
    app = AXI("t")

    class M(BaseModel):
        x: int

    with pytest.raises(DefinitionError, match="reserved"):

        @app.command()
        def b(fields: Annotated[str, Flag()] = "") -> list[M]: ...

    with pytest.raises(DefinitionError, match="twice"):
        app.command(name="c")(lambda: None)
        app.command(name="c")(lambda: None)


def test_run_exits_with_the_command_status():
    examples = str(Path(__file__).resolve().parents[1] / "examples")
    r = subprocess.run(
        [sys.executable, "-m", "todo_axi", "view", "99"], check=False, capture_output=True, text=True,
        env={"PYTHONPATH": f"{SRC}:{examples}", "PATH": ""},
    )
    assert r.returncode == 1
    assert r.stdout.startswith("error: todo 99 not found")
