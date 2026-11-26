"""Agent Skills: generated and custom text, and installing them for agents."""

from pathlib import Path

import pytest

from fastaxi import AXI, DefinitionError
from fastaxi.skill import install_skill, render_skill, skill_status, uninstall_skill


def make_app(**kw: object) -> AXI:
    app = AXI("demo-axi", description="Manage demos", **kw)  # pyright: ignore[reportArgumentType]

    @app.command()
    def ping() -> dict[str, object]:
        """Check the service."""
        return {"ok": True}

    return app


def test_generated_skill_has_frontmatter_marker_and_commands() -> None:
    text = render_skill(make_app())
    assert text.startswith(
        '---\nname: demo-axi\ndescription: "Manage demos. Use the `demo-axi` CLI for this'
    )
    assert "\n---\n<!-- fastaxi managed skill: demo-axi -->\n\n# demo-axi\n" in text
    assert "### demo-axi ping\n" in text
    assert "setup" not in text.split("## Commands")[1]


def test_custom_body_gets_generated_frontmatter_and_placeholders() -> None:
    app = make_app(
        skill="# Demo\n\nRun `{bin}` first. JSON stays {\"a\": 1}.\n\n{usage}\n\n{commands}\n",
        skill_description="Use for demos.",
    )
    text = render_skill(app)
    assert text.startswith('---\nname: demo-axi\ndescription: "Use for demos."\n---\n')
    assert "Run `demo-axi` first. JSON stays {\"a\": 1}." in text
    assert "- Start with `demo-axi` (no arguments)." in text
    assert "### demo-axi ping" in text


def test_custom_frontmatter_is_kept_and_validated(tmp_path: Path) -> None:
    custom = "---\nname: demo\ndescription: Hand written.\nallowed-tools: Bash(demo-axi *)\n---\nBody for {bin}.\n"
    text = render_skill(make_app(skill=custom))
    assert text == (
        "---\nname: demo\ndescription: Hand written.\nallowed-tools: Bash(demo-axi *)\n---\n"
        "<!-- fastaxi managed skill: demo-axi -->\n\nBody for demo-axi.\n"
    )
    path = tmp_path / "SKILL.md"
    path.write_text(custom)
    assert render_skill(make_app(skill=path)) == text

    broken = make_app(skill="---\nname: demo\n---\nNo description.\n")
    with pytest.raises(DefinitionError, match="description"):
        render_skill(broken)
    with pytest.raises(DefinitionError, match="skill: custom skill frontmatter"):
        broken.validate()


def test_install_status_uninstall(tmp_path: Path) -> None:
    app = make_app()
    first = install_skill(app, home=tmp_path)
    assert [(r.agent, r.status) for r in first] == [("claude-code-skill", "installed"), ("agents-skill", "installed")]
    claude = tmp_path / ".claude" / "skills" / "demo-axi" / "SKILL.md"
    assert claude.read_text() == render_skill(app)
    assert {r.status for r in install_skill(app, home=tmp_path)} == {"unchanged"}

    changed = make_app(skill_description="New description.")
    assert {r.status for r in skill_status(changed, home=tmp_path)} == {"outdated"}
    assert {r.status for r in install_skill(changed, home=tmp_path)} == {"updated"}

    assert {r.status for r in uninstall_skill(app, home=tmp_path)} == {"removed"}
    assert not claude.parent.exists()
    assert {r.status for r in skill_status(app, home=tmp_path)} == {"absent"}


def test_project_scope_and_unmanaged_files(tmp_path: Path) -> None:
    app = make_app()
    mine = tmp_path / ".agents" / "skills" / "demo-axi" / "SKILL.md"
    mine.parent.mkdir(parents=True)
    mine.write_text("---\nname: demo-axi\ndescription: mine\n---\n")
    results = {r.agent: r for r in install_skill(app, scope="project", home=tmp_path / "home", project_dir=tmp_path)}
    assert results["claude-code-skill"].status == "installed"
    assert results["agents-skill"].status == "error"
    assert {r.agent: r.status for r in uninstall_skill(app, scope="project", project_dir=tmp_path)} == {
        "claude-code-skill": "removed",
        "agents-skill": "error",
    }
    assert mine.read_text() == "---\nname: demo-axi\ndescription: mine\n---\n"


def test_setup_skill_command(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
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
    assert run("setup skill").stdout.startswith("setup: skill already up to date\n")
    status = run("setup status").stdout
    assert "claude-code-skill,installed" in status
    assert "help[1]: demo-axi setup hooks\n" in status  # hooks not installed, skill is
