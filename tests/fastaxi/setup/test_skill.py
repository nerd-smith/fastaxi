"""Agent Skills: generated and custom text, and installing them for agents."""

from pathlib import Path

import pytest

from fastaxi import AXI, DefinitionError
from fastaxi.setup.skill import (
    install_skill,
    render_skill,
    skill_status,
    uninstall_skill,
)


def make_app(**kw: object) -> AXI:
    demo_axi = AXI("demo-axi", description="Manage demos", **kw)  # pyright: ignore[reportArgumentType]

    @demo_axi.command()
    def ping() -> dict[str, object]:
        """Check the service."""
        return {"ok": True}

    return demo_axi


def test_generated_skill_has_frontmatter_marker_and_commands() -> None:
    """
    GIVEN an app with no custom skill
    WHEN its skill is rendered
    THEN it has generated frontmatter, the managed marker and a section per
        command
    AND the built-in setup commands are left out
    """
    text = render_skill(make_app())
    assert text.startswith(
        '---\nname: demo-axi\ndescription: "Manage demos. Use the `demo-axi` CLI for this',
    )
    assert (
        "\n---\n<!-- fastaxi managed skill: demo-axi -->\n\n# demo-axi\n"
        in text
    )
    assert "### demo-axi ping\n" in text
    assert "setup" not in text.split("## Commands")[1]


def test_custom_body_gets_generated_frontmatter_and_placeholders() -> None:
    """
    GIVEN a custom skill body using {bin}, {usage} and {commands}, and a custom
        description
    WHEN the skill is rendered
    THEN the generated frontmatter uses the custom description and the
        placeholders are filled
    AND other braces, such as JSON, are left alone
    """
    app = make_app(
        skill='# Demo\n\nRun `{bin}` first. JSON stays {"a": 1}.\n\n{usage}\n\n{commands}\n',
        skill_description="Use for demos.",
    )
    text = render_skill(app)
    assert text.startswith(
        '---\nname: demo-axi\ndescription: "Use for demos."\n---\n',
    )
    assert 'Run `demo-axi` first. JSON stays {"a": 1}.' in text
    assert "- Start with `demo-axi` (no arguments)." in text
    assert "### demo-axi ping" in text


def test_custom_frontmatter_is_kept_and_validated(tmp_path: Path) -> None:
    """
    GIVEN a custom skill with its own frontmatter, as a string or as a file
    WHEN the skill is rendered
    THEN the frontmatter is kept as written, with the managed marker added
    AND frontmatter without a description raises DefinitionError, also from
        validate()
    """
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
    with pytest.raises(
        DefinitionError,
        match="skill: custom skill frontmatter",
    ):
        broken.validate()


def test_install_status_uninstall(tmp_path: Path) -> None:
    """
    GIVEN an app
    WHEN its skill is installed, installed again, changed, re-installed and
        uninstalled
    THEN it is reported installed, unchanged, outdated, updated, removed and
        absent in turn
    AND uninstalling also removes the skill's empty directory
    """
    app = make_app()
    first = install_skill(app, home=tmp_path)
    assert [(r.agent, r.status) for r in first] == [
        ("claude-code-skill", "installed"),
        ("agents-skill", "installed"),
    ]
    claude = tmp_path / ".claude" / "skills" / "demo-axi" / "SKILL.md"
    assert claude.read_text() == render_skill(app)
    assert {r.status for r in install_skill(app, home=tmp_path)} == {
        "unchanged",
    }

    changed = make_app(skill_description="New description.")
    assert {r.status for r in skill_status(changed, home=tmp_path)} == {
        "outdated",
    }
    assert {r.status for r in install_skill(changed, home=tmp_path)} == {
        "updated",
    }

    assert {r.status for r in uninstall_skill(app, home=tmp_path)} == {
        "removed",
    }
    assert not claude.parent.exists()
    assert {r.status for r in skill_status(app, home=tmp_path)} == {"absent"}


def test_project_scope_and_unmanaged_files(tmp_path: Path) -> None:
    """
    GIVEN a project with a SKILL.md for this tool that fastaxi did not write
    WHEN the skill is installed and uninstalled with scope="project"
    THEN the other agent's copy is installed and then removed
    AND the hand-written file is reported as an error and left untouched
    """
    app = make_app()
    mine = tmp_path / ".agents" / "skills" / "demo-axi" / "SKILL.md"
    mine.parent.mkdir(parents=True)
    mine.write_text("---\nname: demo-axi\ndescription: mine\n---\n")
    results = {
        r.agent: r
        for r in install_skill(
            app,
            scope="project",
            home=tmp_path / "home",
            project_dir=tmp_path,
        )
    }
    assert results["claude-code-skill"].status == "installed"
    assert results["agents-skill"].status == "error"
    assert {
        r.agent: r.status
        for r in uninstall_skill(app, scope="project", project_dir=tmp_path)
    } == {
        "claude-code-skill": "removed",
        "agents-skill": "error",
    }
    assert mine.read_text() == "---\nname: demo-axi\ndescription: mine\n---\n"
