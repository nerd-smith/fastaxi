"""Session-start hooks that give coding agents ambient context.

Each hook runs the AXI with no arguments (its home view) when an agent session
starts, so the agent sees live state without spending a turn on it.

Targets (mirroring the reference JS SDK, ``axi-sdk-js``):

- Claude Code: ``SessionStart`` hook in ``<root>/.claude/settings.json``
- Codex: ``SessionStart`` hook in ``<root>/.codex/hooks.json``, plus
  ``[features] hooks = true`` in the *user-level* ``~/.codex/config.toml``
- OpenCode: a generated plugin in ``~/.config/opencode/plugins/`` (user) or
  ``<project>/.opencode/plugins/`` (project)

``<root>`` is the home directory for ``scope="user"`` and the project directory
for ``scope="project"``. Every entry carries a marker (the tool's name), so
install is idempotent and uninstall touches nothing else.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

Scope = Literal["user", "project"]
Status = Literal["installed", "updated", "unchanged", "outdated", "removed", "absent", "error"]

DEFAULT_TIMEOUT_SECONDS = 10
OPENCODE_MANAGED_PREFIX = "fastaxi managed opencode plugin:"

JSONDict = dict[str, object]


@dataclass
class Targets:
    claude_settings: Path
    codex_hooks: Path
    codex_config: Path  # always user-level
    opencode_plugin: Path


@dataclass
class TargetResult:
    agent: str
    path: str
    status: Status
    detail: str = ""


def targets_for(marker: str, *, scope: Scope, home: Path, project_dir: Path) -> Targets:
    root = project_dir.resolve() if scope == "project" else home
    plugin_dir = root / ".opencode" / "plugins" if scope == "project" else home / ".config" / "opencode" / "plugins"
    return Targets(
        claude_settings=root / ".claude" / "settings.json",
        codex_hooks=root / ".codex" / "hooks.json",
        codex_config=home / ".codex" / "config.toml",
        opencode_plugin=plugin_dir / f"{opencode_plugin_id(marker)}.js",
    )


def opencode_plugin_id(marker: str) -> str:
    return "axi-" + re.sub(r"[^A-Za-z0-9._-]+", "_", marker)


# -- command resolution ------------------------------------------------------


def hook_command(exec_path: str, marker: str) -> str:
    """The command a hook should run.

    The bare name is used when it resolves on PATH to the same file (so the hook
    survives reinstalls into a different location); otherwise the absolute path.
    """
    real = os.path.realpath(exec_path)
    found = shutil.which(marker)
    if found and os.path.realpath(found) == real:
        return marker
    return os.path.abspath(exec_path)


def installable_exec(exec_path: str) -> str | None:
    """Why ``exec_path`` cannot be used as a hook command, or None if it can."""
    if not exec_path:
        return "cannot tell which executable is running"
    if exec_path.endswith(".py") or os.path.basename(exec_path) in ("python", "python3", "-c"):
        return "running from source (python -m / a .py file); install the tool and run setup from its executable"
    if not (os.path.isfile(exec_path) and os.access(exec_path, os.X_OK)):
        return f"{exec_path} is not an executable file"
    return None


# -- JSON settings (Claude Code and Codex share the shape) --------------------


def _obj(value: object) -> JSONDict | None:
    """``value`` as a JSON object, or None."""
    return cast(JSONDict, value) if isinstance(value, dict) else None


def _arr(value: object) -> list[object] | None:
    """``value`` as a JSON array, or None."""
    return cast(list[object], value) if isinstance(value, list) else None


def _is_managed(hook: object, marker: str) -> bool:
    entry = _obj(hook)
    return entry is not None and marker in str(entry.get("command", ""))


def _group_hooks(group: object) -> list[object] | None:
    obj = _obj(group)
    return _arr(obj.get("hooks")) if obj is not None else None


def has_managed_hook(settings: JSONDict, marker: str) -> bool:
    hooks = _obj(settings.get("hooks"))
    groups = _arr(hooks.get("SessionStart")) if hooks is not None else None
    return any(_is_managed(h, marker) for g in groups or [] for h in _group_hooks(g) or [])


def with_hook(settings: JSONDict, marker: str, command: str, timeout: int) -> tuple[JSONDict, bool]:
    """Return settings with exactly one managed SessionStart hook, and whether anything changed."""
    updated = cast(JSONDict, json.loads(json.dumps(settings)))
    hooks = _obj(updated.get("hooks"))
    if hooks is None:
        hooks = {}
        updated["hooks"] = hooks
    groups = _arr(hooks.get("SessionStart")) or []

    wanted: JSONDict = {"type": "command", "command": command, "timeout": timeout}
    found = False
    kept_groups: list[object] = []
    for group in groups:
        group_obj, entries = _obj(group), _group_hooks(group)
        if group_obj is None or entries is None:
            kept_groups.append(group)
            continue
        kept: list[object] = []
        for hook in entries:
            if not _is_managed(hook, marker):
                kept.append(hook)
            elif not found:
                found = True
                kept.append(wanted)
        if kept:
            group_obj["hooks"] = kept
            kept_groups.append(group_obj)
    if not found:
        kept_groups.append({"matcher": "", "hooks": [wanted]})
    hooks["SessionStart"] = kept_groups
    return updated, updated != settings


def without_hook(settings: JSONDict, marker: str) -> tuple[JSONDict, bool]:
    if not has_managed_hook(settings, marker):
        return settings, False
    updated = cast(JSONDict, json.loads(json.dumps(settings)))
    hooks = _obj(updated["hooks"]) or {}
    groups: list[object] = []
    for group in _arr(hooks["SessionStart"]) or []:
        group_obj, entries = _obj(group), _group_hooks(group)
        if group_obj is None or entries is None:
            groups.append(group)
            continue
        kept = [h for h in entries if not _is_managed(h, marker)]
        if kept:
            group_obj["hooks"] = kept
            groups.append(group_obj)
    if groups:
        hooks["SessionStart"] = groups
    else:
        del hooks["SessionStart"]
    if not hooks:
        del updated["hooks"]
    return updated, True


def _read_json(path: Path) -> JSONDict:
    if not path.exists():
        return {}
    data = _obj(cast(object, json.loads(path.read_text("utf-8") or "{}")))
    if data is None:
        raise ValueError("expected a JSON object at the top level")
    return data


def _write_json(path: Path, data: JSONDict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", "utf-8")


# -- Codex feature flag ------------------------------------------------------

_TABLE = re.compile(r"^\s*(\[{1,2})([^\]]+)(\]{1,2})\s*(?:#.*)?$")
_HOOKS_FLAG = re.compile(r"^\s*hooks\s*=\s*(true|false)\s*(?:#.*)?$")


def with_codex_hooks_feature(content: str) -> tuple[str, bool]:
    """Ensure ``[features] hooks = true`` without disturbing the rest of the file."""
    nl = "\r\n" if "\r\n" in content else "\n"
    if not content.strip():
        return f"[features]{nl}hooks = true{nl}", True
    lines = re.split(r"\r?\n", content)
    in_features = saw_features = False
    for i, line in enumerate(lines):
        table = _TABLE.match(line)
        if table:
            if in_features:
                lines.insert(i, "hooks = true")
                return nl.join(lines), True
            in_features = table.group(1) == "[" and table.group(2).strip() == "features"
            saw_features = saw_features or in_features
            continue
        if in_features:
            flag = _HOOKS_FLAG.match(line)
            if flag:
                if flag.group(1) == "true":
                    return content, False
                lines[i] = line.replace("false", "true", 1)
                return nl.join(lines), True
    if saw_features:
        return content + ("" if content.endswith(nl) else nl) + f"hooks = true{nl}", True
    sep = nl if content.endswith(nl) else nl + nl
    return f"{content}{sep}[features]{nl}hooks = true{nl}", True


# -- OpenCode plugin -----------------------------------------------------------


def opencode_plugin_source(marker: str, command: str, timeout: int) -> str:
    # Adapted from axi-sdk-js (MIT, https://github.com/kunchenguid/axi). One default
    # export works for both OpenCode 2 (`id` + `setup`) and OpenCode 1 (`server`).
    managed = f"{OPENCODE_MANAGED_PREFIX} {marker}"
    return f"""// {managed}
// Generated by fastaxi. Safe to edit only if you remove the managed marker above.
import {{ spawn }} from "node:child_process";

const command = {json.dumps(command)};
const marker = {json.dumps(marker)};
const ambientHeader = {json.dumps(f"## AXI ambient context: {marker}")};
const timeoutMs = {timeout * 1000};

function runHomeView(cwd) {{
  return new Promise((resolve) => {{
    const child = spawn(command, [], {{
      cwd: typeof cwd === "string" && cwd.length > 0 ? cwd : process.cwd(),
      env: process.env,
      shell: false,
      stdio: ["ignore", "pipe", "pipe"],
    }});
    let stdout = "";
    let stderr = "";
    let settled = false;
    const timer = setTimeout(() => {{
      if (settled) return;
      settled = true;
      child.kill("SIGTERM");
      resolve("error: " + marker + " ambient context timed out after " + timeoutMs + "ms");
    }}, timeoutMs);
    child.stdout?.setEncoding("utf-8");
    child.stderr?.setEncoding("utf-8");
    child.stdout?.on("data", (chunk) => {{ stdout += chunk; }});
    child.stderr?.on("data", (chunk) => {{ stderr += chunk; }});
    child.on("error", (error) => {{
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve("error: " + marker + " ambient context failed: " + error.message);
    }});
    child.on("close", (code) => {{
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      if (code === 0) {{ resolve(stdout.trim()); return; }}
      const message = (stdout || stderr || marker + " exited with code " + code).trim();
      resolve("error: " + marker + " ambient context failed: " + message);
    }});
  }});
}}

function ambientContextFor(directory) {{
  const cache = new Map();
  return async (sessionID) => {{
    const key = sessionID ?? "__global__";
    let view = cache.get(key);
    if (view === undefined) {{
      view = await runHomeView(directory);
      cache.set(key, view);
    }}
    return view.length === 0 ? "" : ambientHeader + "\\n" + view;
  }};
}}

export default {{
  id: {json.dumps(opencode_plugin_id(marker))},
  async setup(ctx) {{
    const ambientContext = ambientContextFor(ctx.location.directory);
    await ctx.session.hook("context", async (event) => {{
      const text = await ambientContext(event.sessionID);
      if (text) event.system.push({{ type: "text", text }});
    }});
  }},
  async server({{ directory }}) {{
    const ambientContext = ambientContextFor(directory);
    return {{
      "experimental.chat.system.transform": async (input, output) => {{
        const text = await ambientContext(input.sessionID);
        if (text) output.system.push(text);
      }},
    }};
  }},
}};
"""


def _is_managed_plugin(path: Path, marker: str) -> bool:
    return path.exists() and f"{OPENCODE_MANAGED_PREFIX} {marker}" in path.read_text("utf-8")


# -- public operations ---------------------------------------------------------


def install(
    marker: str,
    command: str,
    *,
    scope: Scope = "user",
    home: Path | None = None,
    project_dir: Path | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> list[TargetResult]:
    """Install or repair all hooks. Safe to run repeatedly."""
    t = targets_for(marker, scope=scope, home=home or Path.home(), project_dir=project_dir or Path.cwd())
    results: list[TargetResult] = []

    for agent, path in (("claude-code", t.claude_settings), ("codex", t.codex_hooks)):
        try:
            current = _read_json(path)
            had = has_managed_hook(current, marker)
            updated, changed = with_hook(current, marker, command, timeout)
            if changed:
                _write_json(path, updated)
            status: Status = ("updated" if had else "installed") if changed else "unchanged"
            results.append(TargetResult(agent, str(path), status))
        except (OSError, ValueError) as exc:
            results.append(TargetResult(agent, str(path), "error", str(exc)))

    try:
        content = t.codex_config.read_text("utf-8") if t.codex_config.exists() else ""
        new_content, changed = with_codex_hooks_feature(content)
        if changed:
            t.codex_config.parent.mkdir(parents=True, exist_ok=True)
            t.codex_config.write_text(new_content, "utf-8")
        results.append(TargetResult("codex-feature", str(t.codex_config), "installed" if changed else "unchanged"))
    except OSError as exc:
        results.append(TargetResult("codex-feature", str(t.codex_config), "error", str(exc)))

    plugin = t.opencode_plugin
    try:
        source = opencode_plugin_source(marker, command, timeout)
        if plugin.exists() and not _is_managed_plugin(plugin, marker):
            results.append(TargetResult("opencode", str(plugin), "error", "refusing to overwrite an unmanaged plugin"))
        elif plugin.exists() and plugin.read_text("utf-8") == source:
            results.append(TargetResult("opencode", str(plugin), "unchanged"))
        else:
            existed = plugin.exists()
            plugin.parent.mkdir(parents=True, exist_ok=True)
            plugin.write_text(source, "utf-8")
            results.append(TargetResult("opencode", str(plugin), "updated" if existed else "installed"))
    except OSError as exc:
        results.append(TargetResult("opencode", str(plugin), "error", str(exc)))
    return results


def status(
    marker: str, *, scope: Scope = "user", home: Path | None = None, project_dir: Path | None = None
) -> list[TargetResult]:
    """Report what is installed. Never writes."""
    t = targets_for(marker, scope=scope, home=home or Path.home(), project_dir=project_dir or Path.cwd())
    results: list[TargetResult] = []
    for agent, path in (("claude-code", t.claude_settings), ("codex", t.codex_hooks)):
        try:
            installed = has_managed_hook(_read_json(path), marker)
            results.append(TargetResult(agent, str(path), "installed" if installed else "absent"))
        except (OSError, ValueError) as exc:
            results.append(TargetResult(agent, str(path), "error", str(exc)))
    try:
        content = t.codex_config.read_text("utf-8") if t.codex_config.exists() else ""
        enabled = not with_codex_hooks_feature(content)[1]
        results.append(TargetResult("codex-feature", str(t.codex_config), "installed" if enabled else "absent"))
    except OSError as exc:
        results.append(TargetResult("codex-feature", str(t.codex_config), "error", str(exc)))
    plugin_installed = _is_managed_plugin(t.opencode_plugin, marker)
    results.append(TargetResult("opencode", str(t.opencode_plugin), "installed" if plugin_installed else "absent"))
    return results


def uninstall(
    marker: str, *, scope: Scope = "user", home: Path | None = None, project_dir: Path | None = None
) -> list[TargetResult]:
    """Remove only this tool's managed entries.

    The Codex ``[features] hooks`` flag is left alone: other tools may rely on it.
    """
    t = targets_for(marker, scope=scope, home=home or Path.home(), project_dir=project_dir or Path.cwd())
    results: list[TargetResult] = []
    for agent, path in (("claude-code", t.claude_settings), ("codex", t.codex_hooks)):
        try:
            if not path.exists():
                results.append(TargetResult(agent, str(path), "absent"))
                continue
            updated, changed = without_hook(_read_json(path), marker)
            if changed:
                _write_json(path, updated)
            results.append(TargetResult(agent, str(path), "removed" if changed else "absent"))
        except (OSError, ValueError) as exc:
            results.append(TargetResult(agent, str(path), "error", str(exc)))
    plugin = t.opencode_plugin
    try:
        if not plugin.exists():
            results.append(TargetResult("opencode", str(plugin), "absent"))
        elif _is_managed_plugin(plugin, marker):
            plugin.unlink()
            results.append(TargetResult("opencode", str(plugin), "removed"))
        else:
            results.append(TargetResult("opencode", str(plugin), "error", "refusing to remove an unmanaged plugin"))
    except OSError as exc:
        results.append(TargetResult("opencode", str(plugin), "error", str(exc)))
    return results
