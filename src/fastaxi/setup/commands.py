from __future__ import annotations

from typing import Literal

from fastaxi.axi import AXI, Command, Group
from fastaxi.errors import AxiError
from fastaxi.help import tilde

from . import hooks as hooks_mod
from ._managed import TargetResult
from .skill import install_skill, skill_status, uninstall_skill


def _rows(
    results: list[TargetResult],
) -> tuple[list[dict[str, object]], list[str]]:
    rows: list[dict[str, object]] = [
        {
            "agent": result.agent,
            "status": result.status,
            "path": tilde(result.path),
        }
        for result in results
    ]
    errors = [
        f"{result.agent}: {result.detail}"
        for result in results
        if result.status == "error"
    ]
    return rows, errors


def build(app: AXI) -> dict[str, Command | Group]:
    """The built-in ``setup`` group (hooks, skill, status, uninstall) for ``app``, keyed by name."""
    setup = Group(
        "setup",
        app,
        help="Connect this tool to coding agents (session hooks, skill)",
    )

    @setup.command(name="hooks")
    def setup_hooks(
        scope: Literal["user", "project"] = "user",
        timeout: int = hooks_mod.DEFAULT_TIMEOUT_SECONDS,
    ) -> dict[str, object]:
        """Install or repair session-start hooks for Claude Code, Codex and OpenCode.

        Safe to re-run: existing entries are updated in place, never duplicated.

        Args:
            scope: Install for your user, or for the project in the current directory.
            timeout: Seconds agents wait for the home view.

        Examples:
            {bin} setup hooks
            {bin} setup hooks --scope project
        """
        exec_path = app.exec_path()
        problem = hooks_mod.installable_exec(exec_path)
        if problem:
            raise AxiError("cannot install hooks", hint=problem)
        command = hooks_mod.hook_command(exec_path, app.name)
        results = hooks_mod.install(
            app.name,
            command,
            scope=scope,
            timeout=timeout,
        )
        rows, errors = _rows(results)
        if errors:
            raise AxiError(
                "some hooks could not be installed",
                targets=rows,
                errors=errors,
            )
        unchanged = all(result.status == "unchanged" for result in results)
        return {
            "setup": "hooks already up to date"
            if unchanged
            else "hooks installed",
            "scope": scope,
            "command": command,
            "targets": rows,
            "help": [f"{app.name} setup status", f"{app.name} setup uninstall"],
        }

    @setup.command(name="skill")
    def setup_skill(
        scope: Literal["user", "project"] = "user",
    ) -> dict[str, object]:
        """Install or update this tool's Agent Skill for Claude Code, Codex and OpenCode.

        Writes SKILL.md to .claude/skills and .agents/skills. Safe to re-run; a SKILL.md
        that fastaxi did not write is never overwritten.

        Args:
            scope: Install for your user, or for the project in the current directory.

        Examples:
            {bin} setup skill
            {bin} setup skill --scope project
        """
        results = install_skill(app, scope=scope)
        rows, errors = _rows(results)
        if errors:
            raise AxiError(
                "the skill could not be installed everywhere",
                targets=rows,
                errors=errors,
            )
        unchanged = all(result.status == "unchanged" for result in results)
        return {
            "setup": "skill already up to date"
            if unchanged
            else "skill installed",
            "scope": scope,
            "targets": rows,
            "help": [f"{app.name} setup status", f"{app.name} setup uninstall"],
        }

    @setup.command(name="status")
    def setup_status(
        scope: Literal["user", "project"] = "user",
    ) -> dict[str, object]:
        """Show which session hooks and skills are installed. Changes nothing.

        Args:
            scope: Check your user config, or the project in the current directory.
        """
        hook_rows, errors = _rows(hooks_mod.status(app.name, scope=scope))
        skill_rows, _ = _rows(skill_status(app, scope=scope))
        out: dict[str, object] = {
            "scope": scope,
            "targets": hook_rows + skill_rows,
        }
        if errors:
            out["errors"] = errors
        flag = " --scope project" if scope == "project" else ""
        fixes: list[str] = []
        if any(result["status"] == "absent" for result in hook_rows):
            fixes.append(f"{app.name} setup hooks{flag}")
        if any(
            result["status"] in ("absent", "outdated") for result in skill_rows
        ):
            fixes.append(f"{app.name} setup skill{flag}")
        if fixes:
            out["help"] = fixes
        return out

    @setup.command(name="uninstall")
    def setup_uninstall(
        scope: Literal["user", "project"] = "user",
    ) -> dict[str, object]:
        """Remove this tool's session hooks and skill. Other tools' entries are left alone.

        Args:
            scope: Remove from your user config, or from the project in the current directory.
        """
        rows, errors = _rows(
            hooks_mod.uninstall(app.name, scope=scope)
            + uninstall_skill(app, scope=scope),
        )
        if errors:
            raise AxiError(
                "some entries could not be removed",
                targets=rows,
                errors=errors,
            )
        return {
            "setup": "hooks and skill removed",
            "scope": scope,
            "targets": rows,
        }

    return {"setup": setup}
