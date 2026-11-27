"""The built-in ``setup`` commands, run through the CLI."""

import functools
import os
import stat
from pathlib import Path

import pytest

from fastaxi import AXI


def test_setup_builtin_commands(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    GIVEN the todo-axi example run from an installed executable
    WHEN setup hooks, setup status and setup uninstall are run
    THEN the hooks are installed once, reported, then removed
    AND when run from source (__main__.py), setup hooks refuses and exits 1
    """
    from todo_axi.cli import app

    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", "")
    exe = tmp_path / "todo-axi"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)

    run = functools.partial(app.invoke, prog=str(exe))
    r = run("setup hooks")
    assert r.exit_code == 0
    assert r.stdout.startswith(
        f"setup: hooks installed\nscope: user\ncommand: {exe}\n",
    )
    assert "  claude-code,installed,~/.claude/settings.json\n" in r.stdout
    assert run("setup hooks").stdout.startswith(
        "setup: hooks already up to date\n",
    )
    assert "claude-code,installed" in run("setup status").stdout
    assert run("setup uninstall").stdout.startswith(
        "setup: hooks and skill removed\n",
    )

    refused = app.invoke("setup hooks", prog=os.path.join("x", "__main__.py"))
    assert refused.exit_code == 1
    assert refused.stdout.startswith("error: cannot install hooks\n")


def make_app(**kw: object) -> AXI:
    app = AXI("demo-axi", description="Manage demos", **kw)  # pyright: ignore[reportArgumentType]

    @app.command()
    def ping() -> dict[str, object]:
        """Check the service."""
        return {"ok": True}

    return app


def test_setup_skill_command(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    GIVEN an app with no hooks or skill installed
    WHEN setup skill is run twice, then setup status
    THEN the skill is installed for both agents, then reported as up to date
    AND status shows the skill installed and suggests setup hooks
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    run = make_app().invoke
    r = run("setup skill")
    assert r.exit_code == 0
    assert r.stdout == (
        "setup: skill installed\nscope: user\ntargets[2]{agent,status,path}:\n"
        "  claude-code-skill,installed,~/.claude/skills/demo-axi/SKILL.md\n"
        "  agents-skill,installed,~/.agents/skills/demo-axi/SKILL.md\n"
        "help[2]: demo-axi setup status,demo-axi setup uninstall\n"
    )
    assert run("setup skill").stdout.startswith(
        "setup: skill already up to date\n",
    )
    status = run("setup status").stdout
    assert "claude-code-skill,installed" in status
    assert (
        "help[1]: demo-axi setup hooks\n" in status
    )  # hooks not installed, skill is
