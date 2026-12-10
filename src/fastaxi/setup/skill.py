"""Agent Skills (``SKILL.md``) for an AXI: render and install for agents.

By default the skill is generated from the AXI's own help text. Apps can supply
their own with ``AXI(skill=...)`` (a string or a ``Path``):

- Text without frontmatter gets a generated ``name``/``description`` header.
- Text that starts with ``---`` frontmatter is used as-is (it must set ``name``
  and ``description``; Codex requires both).
- ``{bin}`` is replaced with the tool name, ``{usage}`` with the standard "how to
  use an AXI" notes, and ``{commands}`` with the generated command reference.

Installed copies carry a marker comment so fastaxi never overwrites or removes a
``SKILL.md`` it did not write.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING

from fastaxi.errors import DefinitionError
from fastaxi.help import command_help

from ._managed import (
    Scope,
    TargetResult,
    managed_status,
    remove_managed,
    resolve_dirs,
    write_managed,
)

if TYPE_CHECKING:
    from fastaxi.axi import AXI

MANAGED_PREFIX = "<!-- fastaxi managed skill:"
_FRONTMATTER = re.compile(
    r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)",
    re.DOTALL,
)


def skill_name(app: AXI) -> str:
    """The skill's name: the app name, lowercased and hyphenated, at most 64 characters."""
    return re.sub(r"[^a-z0-9-]+", "-", app.name.lower()).strip("-")[:64]


def _marker(app: AXI) -> str:
    return f"{MANAGED_PREFIX} {skill_name(app)} -->"


def _summary(app: AXI) -> str:
    return app.description.rstrip(".") or f"The {app.name} command-line tool"


def default_description(app: AXI) -> str:
    """The generated frontmatter ``description``: what the tool is for and how to start."""
    return (
        f"{_summary(app)}. Use the `{app.name}` CLI for this: run `{app.name}` with no arguments to see "
        f"current state, then follow its suggested commands."
    )


def usage_section(app: AXI) -> str:
    """The standard "how to use an AXI" notes that ``{usage}`` expands to."""
    name = app.name
    return "\n".join(
        [
            f"- Start with `{name}` (no arguments). It prints live state and suggested next commands.",
            "- Output is TOON or CSV, not JSON. List commands print a `count:` line with the total.",
            "- List commands show a few fields by default; pass `--fields a,b` or `--fields all` for more.",
            "- Long text is truncated; the output says so and suggests the same command with `--full`.",
            "- Paginated commands take `--limit` and `--offset`; when a list is cut short, the output suggests the next page.",
            (
                "- Errors are printed on stdout with a hint. Exit code 1 means the command failed; "
                "2 means it was called wrongly (unknown flag, bad value)."
            ),
            "- Commands never prompt. Re-running a mutation that already happened is a no-op.",
            f"- Run `{name} <command> --help` for any command's flags.",
        ],
    )


def commands_section(app: AXI) -> str:
    """Help for every user command, one Markdown section each; ``{commands}`` expands to this."""
    blocks = [
        f"### {cmd.full_name}\n\n```\n{command_help(cmd).rstrip()}\n```"
        for cmd in app.commands(builtins=False)
        if cmd.name
    ]
    return "\n\n".join(blocks)


def _default_body(app: AXI) -> str:
    return f"# {{bin}}\n\n{_summary(app)}.\n\n## How to use it\n\n{{usage}}\n\n## Commands\n\n{{commands}}\n"


def _custom_text(app: AXI) -> str | None:
    if app.skill is None:
        return None
    if isinstance(app.skill, Path):
        try:
            return app.skill.read_text("utf-8")
        except OSError as exc:
            raise DefinitionError(
                f"skill file {app.skill} cannot be read ({exc})",
            ) from exc
    return app.skill


def _fill(app: AXI, text: str) -> str:
    # Replace only our placeholders, so other braces (code samples, JSON) are left alone.
    return app.fill_bin(
        text.replace("{usage}", usage_section(app)).replace(
            "{commands}",
            commands_section(app),
        ),
    )


def render_skill(app: AXI) -> str:
    """The full SKILL.md for ``app``: custom text if the app sets one, otherwise generated."""
    text = _custom_text(app)
    if text is None:
        text = _default_body(app)
    match = _FRONTMATTER.match(text)
    if match:
        frontmatter, body = match.group(1), text[match.end() :]
        for key in ("name", "description"):
            if not re.search(rf"^{key}\s*:", frontmatter, re.MULTILINE):
                raise DefinitionError(
                    f"custom skill frontmatter must set {key!r} (Codex requires name and description)",
                )
    else:
        description = (app.skill_description or default_description(app))[:1024]
        frontmatter = f"name: {skill_name(app)}\ndescription: {json.dumps(description, ensure_ascii=False)}"
        body = text
    body = _fill(app, body).lstrip("\n")
    return f"---\n{frontmatter}\n---\n{_marker(app)}\n\n{body.rstrip()}\n"


# -- installing for agents (<tool> setup skill) -------------------------------------


def skill_targets(
    app: AXI,
    *,
    scope: Scope,
    home: Path | None = None,
    project_dir: Path | None = None,
) -> list[tuple[str, Path]]:
    """Where agents look for skills.

    ``.claude/skills`` is read by Claude Code; ``.agents/skills`` by Codex. OpenCode
    reads both.
    """
    root, _ = resolve_dirs(scope, home, project_dir)
    name = skill_name(app)
    return [
        ("claude-code-skill", root / ".claude" / "skills" / name / "SKILL.md"),
        ("agents-skill", root / ".agents" / "skills" / name / "SKILL.md"),
    ]


def install_skill(
    app: AXI,
    *,
    scope: Scope = "user",
    home: Path | None = None,
    project_dir: Path | None = None,
) -> list[TargetResult]:
    """Write SKILL.md for each agent. Never overwrites a SKILL.md that fastaxi did not write."""
    text = render_skill(app)
    return [
        write_managed(agent, path, text, _marker(app), "SKILL.md")
        for agent, path in skill_targets(
            app,
            scope=scope,
            home=home,
            project_dir=project_dir,
        )
    ]


def skill_status(
    app: AXI,
    *,
    scope: Scope = "user",
    home: Path | None = None,
    project_dir: Path | None = None,
) -> list[TargetResult]:
    """Whether each agent's SKILL.md is installed, outdated or absent. Never writes."""
    text = render_skill(app)
    return [
        managed_status(agent, path, text, _marker(app))
        for agent, path in skill_targets(
            app,
            scope=scope,
            home=home,
            project_dir=project_dir,
        )
    ]


def uninstall_skill(
    app: AXI,
    *,
    scope: Scope = "user",
    home: Path | None = None,
    project_dir: Path | None = None,
) -> list[TargetResult]:
    """Remove the SKILL.md copies fastaxi wrote, and their directories once empty."""
    return [
        remove_managed(agent, path, _marker(app), "SKILL.md", prune_dir=True)
        for agent, path in skill_targets(
            app,
            scope=scope,
            home=home,
            project_dir=project_dir,
        )
    ]
