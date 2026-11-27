"""Session-start hooks. Everything runs against a temporary home directory."""

import json
import stat
from pathlib import Path

import pytest

from fastaxi.setup import hooks

MARKER = "todo-axi"


def _settings(path: Path) -> dict[str, object]:
    return json.loads(path.read_text())


def test_install_is_idempotent_and_writes_all_targets(tmp_path: Path) -> None:
    """
    GIVEN an empty home directory
    WHEN hooks are installed twice
    THEN the first install writes the Claude Code, Codex and OpenCode hooks and
        the Codex feature flag
    AND the second install changes nothing
    """
    first = hooks.install(MARKER, MARKER, home=tmp_path)
    assert [(r.agent, r.status) for r in first] == [
        ("claude-code", "installed"),
        ("codex", "installed"),
        ("codex-feature", "installed"),
        ("opencode", "installed"),
    ]
    again = hooks.install(MARKER, MARKER, home=tmp_path)
    assert {r.status for r in again} == {"unchanged"}

    claude = _settings(tmp_path / ".claude" / "settings.json")
    assert claude == {
        "hooks": {
            "SessionStart": [
                {
                    "matcher": "",
                    "hooks": [
                        {"type": "command", "command": MARKER, "timeout": 10},
                    ],
                },
            ],
        },
    }
    assert (
        tmp_path / ".codex" / "config.toml"
    ).read_text() == "[features]\nhooks = true\n"
    plugin = (
        tmp_path / ".config" / "opencode" / "plugins" / "axi-todo-axi.js"
    ).read_text()
    assert plugin.startswith("// fastaxi managed opencode plugin: todo-axi\n")
    assert 'const command = "todo-axi";' in plugin


def test_install_updates_in_place_and_keeps_other_hooks(tmp_path: Path) -> None:
    """
    GIVEN Claude Code settings with other settings, another tool's hook and an
        old hook for this tool
    WHEN hooks are installed, then uninstalled
    THEN the old hook is replaced in place and everything else is kept
    AND uninstalling removes only this tool's hook
    """
    path = tmp_path / ".claude" / "settings.json"
    path.parent.mkdir()
    other = {"type": "command", "command": "other-tool"}
    path.write_text(
        json.dumps(
            {
                "theme": "dark",
                "hooks": {
                    "SessionStart": [
                        {
                            "matcher": "",
                            "hooks": [
                                other,
                                {"type": "command", "command": "/old/todo-axi"},
                            ],
                        },
                    ],
                    "Stop": [
                        {"hooks": [{"type": "command", "command": "notify"}]},
                    ],
                },
            },
        ),
    )
    results = hooks.install(MARKER, MARKER, home=tmp_path)
    assert results[0].status == "updated"
    data = _settings(path)
    assert data["theme"] == "dark"
    hooks_obj = data["hooks"]
    assert isinstance(hooks_obj, dict)
    assert hooks_obj["Stop"] == [
        {"hooks": [{"type": "command", "command": "notify"}]},
    ]
    assert hooks_obj["SessionStart"] == [
        {
            "matcher": "",
            "hooks": [
                other,
                {"type": "command", "command": MARKER, "timeout": 10},
            ],
        },
    ]

    hooks.uninstall(MARKER, home=tmp_path)
    after = _settings(path)
    assert after["hooks"] == {
        "SessionStart": [{"matcher": "", "hooks": [other]}],
        "Stop": hooks_obj["Stop"],
    }


def test_uninstall_removes_empty_structures_but_keeps_codex_feature(
    tmp_path: Path,
) -> None:
    """
    GIVEN installed hooks
    WHEN they are uninstalled
    THEN every hook is reported removed and emptied settings are cleaned up
    AND the Codex feature flag stays, since other tools may rely on it
    """
    hooks.install(MARKER, MARKER, home=tmp_path)
    results = hooks.uninstall(MARKER, home=tmp_path)
    assert {r.status for r in results} == {"removed"}
    assert _settings(tmp_path / ".claude" / "settings.json") == {}
    assert (
        tmp_path / ".codex" / "config.toml"
    ).exists()  # shared with other tools
    assert [r.status for r in hooks.status(MARKER, home=tmp_path)] == [
        "absent",
        "absent",
        "installed",
        "absent",
    ]


def test_project_scope(tmp_path: Path) -> None:
    """
    GIVEN separate home and project directories
    WHEN hooks are installed with scope="project"
    THEN the hook files go in the project directory
    AND the Codex feature flag still goes in the user's home
    """
    home, project = tmp_path / "home", tmp_path / "repo"
    hooks.install(
        MARKER,
        MARKER,
        scope="project",
        home=home,
        project_dir=project,
    )
    assert (project / ".claude" / "settings.json").exists()
    assert (project / ".codex" / "hooks.json").exists()
    assert (project / ".opencode" / "plugins" / "axi-todo-axi.js").exists()
    assert (
        home / ".codex" / "config.toml"
    ).exists()  # the feature flag is always user-level
    assert not (home / ".claude").exists()


def test_never_overwrites_an_unmanaged_opencode_plugin(tmp_path: Path) -> None:
    """
    GIVEN an OpenCode plugin file that fastaxi did not write
    WHEN hooks are installed and uninstalled
    THEN both report an error for OpenCode and the file is left untouched
    """
    plugin = tmp_path / ".config" / "opencode" / "plugins" / "axi-todo-axi.js"
    plugin.parent.mkdir(parents=True)
    plugin.write_text("// my own plugin\n")
    install = {r.agent: r for r in hooks.install(MARKER, MARKER, home=tmp_path)}
    assert install["opencode"].status == "error"
    uninstall = {r.agent: r for r in hooks.uninstall(MARKER, home=tmp_path)}
    assert uninstall["opencode"].status == "error"
    assert plugin.read_text() == "// my own plugin\n"


@pytest.mark.parametrize(
    ("before", "after", "changed"),
    [
        ("", "[features]\nhooks = true\n", True),
        ('model = "x"\n', 'model = "x"\n\n[features]\nhooks = true\n', True),
        (
            "[features]\nother = 1\n",
            "[features]\nother = 1\nhooks = true\n",
            True,
        ),
        (
            "[features]\nhooks = false # off\n[mcp]\n",
            "[features]\nhooks = true # off\n[mcp]\n",
            True,
        ),
        (
            "[features]\nx = 1\n[mcp]\nhooks = false\n",
            "[features]\nx = 1\nhooks = true\n[mcp]\nhooks = false\n",
            True,
        ),
        ("[features]\nhooks = true\n", "[features]\nhooks = true\n", False),
    ],
)
def test_codex_feature_flag_editing(
    before: str,
    after: str,
    changed: bool,
) -> None:
    """
    GIVEN a Codex config.toml in one of several shapes
    WHEN the hooks feature flag is ensured
    THEN "[features] hooks = true" is added or switched on without disturbing
        the rest
    AND a file that already has it is reported unchanged
    """
    assert hooks.with_codex_hooks_feature(before) == (after, changed)


def test_hook_command_prefers_bare_name_on_path(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    GIVEN an installed executable
    WHEN the hook command is chosen with the executable on PATH and off it
    THEN it is the bare name when PATH finds the same file, otherwise the
        absolute path
    AND a script run from source (__main__.py) cannot be installed
    """
    exe = tmp_path / "bin" / MARKER
    exe.parent.mkdir()
    exe.write_text("#!/bin/sh\n")
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", str(exe.parent))
    assert hooks.hook_command(str(exe), MARKER) == MARKER
    monkeypatch.setenv("PATH", "")
    assert hooks.hook_command(str(exe), MARKER) == str(exe)
    assert hooks.installable_exec(str(exe)) is None
    assert hooks.installable_exec("/x/__main__.py") is not None
