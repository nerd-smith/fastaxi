"""The built-in ``setup`` commands, run through the CLI."""

from pathlib import Path

import pytest

from fastaxi import AXI


def make_app(**kw: object) -> AXI:
    demo_axi = AXI("demo-axi", description="Manage demos", **kw)  # pyright: ignore[reportArgumentType]

    @demo_axi.command()
    def ping() -> dict[str, object]:
        """Check the service."""
        return {"ok": True}

    return demo_axi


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
