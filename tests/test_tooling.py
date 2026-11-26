"""Skill generation."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"


# -- skill -----------------------------------------------------------------------


def test_example_skill_is_up_to_date() -> None:
    """The committed examples/skills/todo-axi/SKILL.md must match the CLI."""
    from todo_axi.cli import app

    assert (EXAMPLES / "skills" / "todo-axi" / "SKILL.md").read_text("utf-8") == app.render_skill()


def test_skill_render() -> None:
    from todo_axi.cli import app

    text = app.render_skill()
    assert text.startswith('---\nname: todo-axi\ndescription: "Track todos')
    assert "### todo-axi list\n" in text and "### todo-axi setup" not in text
