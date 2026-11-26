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

from .app import AXI
from .errors import DefinitionError
from .help import command_help
from .hooks import Scope, TargetResult

SKIP = {"setup"}  # administrative built-in agents never need
MANAGED_PREFIX = "<!-- fastaxi managed skill:"
_FRONTMATTER = re.compile(r"\A---\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.DOTALL)


def skill_name(app: AXI) -> str:
    return re.sub(r"[^a-z0-9-]+", "-", app.name.lower()).strip("-")[:64]


def _marker(app: AXI) -> str:
    return f"{MANAGED_PREFIX} {skill_name(app)} -->"


def _summary(app: AXI) -> str:
    return app.description.rstrip(".") or f"The {app.name} command-line tool"


def default_description(app: AXI) -> str:
    return (
        f"{_summary(app)}. Use the `{app.name}` CLI for this: run `{app.name}` with no arguments to see "
        f"current state, then follow its suggested commands."
    )


def usage_section(app: AXI) -> str:
    name = app.name
    return "\n".join([
        f"- Start with `{name}` (no arguments). It prints live state and suggested next commands.",
        "- Output is TOON or CSV, not JSON. List commands print a `count:` line with the total.",
        "- List commands show a few fields by default; pass `--fields a,b` or `--fields all` for more.",
        "- Long text is truncated; the output says so and suggests the same command with `--full`.",
        (
            "- Errors are printed on stdout with a hint. Exit code 1 means the command failed; "
            "2 means it was called wrongly (unknown flag, bad value)."
        ),
        "- Commands never prompt. Re-running a mutation that already happened is a no-op.",
        f"- Run `{name} <command> --help` for any command's flags.",
    ])


def commands_section(app: AXI) -> str:
    blocks = [
        f"### {cmd.full_name}\n\n```\n{command_help(cmd).rstrip()}\n```"
        for cmd in app.commands()
        if cmd.name and cmd.full_name.split()[1] not in SKIP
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
            raise DefinitionError(f"skill file {app.skill} cannot be read ({exc})") from exc
    return app.skill


def _fill(app: AXI, text: str) -> str:
    # Replace only our placeholders, so other braces (code samples, JSON) are left alone.
    return (
        text.replace("{usage}", usage_section(app))
        .replace("{commands}", commands_section(app))
        .replace("{bin}", app.name)
    )


def render_skill(app: AXI) -> str:
    """The full SKILL.md for ``app``: custom text if the app sets one, otherwise generated."""
    text = _custom_text(app)
    if text is None:
        text = _default_body(app)
    match = _FRONTMATTER.match(text)
    if match:
        frontmatter, body = match.group(1), text[match.end():]
        for key in ("name", "description"):
            if not re.search(rf"^{key}\s*:", frontmatter, re.MULTILINE):
                raise DefinitionError(f"custom skill frontmatter must set {key!r} (Codex requires name and description)")
    else:
        description = (app.skill_description or default_description(app))[:1024]
        frontmatter = f"name: {skill_name(app)}\ndescription: {json.dumps(description, ensure_ascii=False)}"
        body = text
    body = _fill(app, body).lstrip("\n")
    return f"---\n{frontmatter}\n---\n{_marker(app)}\n\n{body.rstrip()}\n"


# -- installing for agents (<tool> setup skill) -------------------------------------


def skill_targets(app: AXI, *, scope: Scope, home: Path, project_dir: Path) -> list[tuple[str, Path]]:
    """Where agents look for skills.

    ``.claude/skills`` is read by Claude Code; ``.agents/skills`` by Codex. OpenCode
    reads both.
    """
    root = project_dir.resolve() if scope == "project" else home
    name = skill_name(app)
    return [
        ("claude-code-skill", root / ".claude" / "skills" / name / "SKILL.md"),
        ("agents-skill", root / ".agents" / "skills" / name / "SKILL.md"),
    ]


def _is_managed(path: Path, app: AXI) -> bool:
    return path.exists() and _marker(app) in path.read_text("utf-8")


def install_skill(
    app: AXI, *, scope: Scope = "user", home: Path | None = None, project_dir: Path | None = None
) -> list[TargetResult]:
    text = render_skill(app)
    results: list[TargetResult] = []
    for agent, path in skill_targets(app, scope=scope, home=home or Path.home(), project_dir=project_dir or Path.cwd()):
        try:
            if path.exists() and not _is_managed(path, app):
                results.append(TargetResult(agent, str(path), "error", "refusing to overwrite an unmanaged SKILL.md"))
            elif path.exists() and path.read_text("utf-8") == text:
                results.append(TargetResult(agent, str(path), "unchanged"))
            else:
                existed = path.exists()
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, "utf-8")
                results.append(TargetResult(agent, str(path), "updated" if existed else "installed"))
        except OSError as exc:
            results.append(TargetResult(agent, str(path), "error", str(exc)))
    return results


def skill_status(
    app: AXI, *, scope: Scope = "user", home: Path | None = None, project_dir: Path | None = None
) -> list[TargetResult]:
    text = render_skill(app)
    results: list[TargetResult] = []
    for agent, path in skill_targets(app, scope=scope, home=home or Path.home(), project_dir=project_dir or Path.cwd()):
        if not _is_managed(path, app):
            results.append(TargetResult(agent, str(path), "absent"))
        elif path.read_text("utf-8") != text:
            results.append(TargetResult(agent, str(path), "outdated"))
        else:
            results.append(TargetResult(agent, str(path), "installed"))
    return results


def uninstall_skill(
    app: AXI, *, scope: Scope = "user", home: Path | None = None, project_dir: Path | None = None
) -> list[TargetResult]:
    results: list[TargetResult] = []
    for agent, path in skill_targets(app, scope=scope, home=home or Path.home(), project_dir=project_dir or Path.cwd()):
        try:
            if not path.exists():
                results.append(TargetResult(agent, str(path), "absent"))
            elif not _is_managed(path, app):
                results.append(TargetResult(agent, str(path), "error", "refusing to remove an unmanaged SKILL.md"))
            else:
                path.unlink()
                if not any(path.parent.iterdir()):
                    path.parent.rmdir()
                results.append(TargetResult(agent, str(path), "removed"))
        except OSError as exc:
            results.append(TargetResult(agent, str(path), "error", str(exc)))
    return results
