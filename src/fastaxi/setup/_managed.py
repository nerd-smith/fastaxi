from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypeAlias

Scope: TypeAlias = Literal["user", "project"]
Status: TypeAlias = Literal[
    "installed",
    "updated",
    "unchanged",
    "outdated",
    "removed",
    "absent",
    "error",
]


@dataclass
class TargetResult:
    """What happened to one target file: which agent, where, its status, and error detail."""

    agent: str
    path: str
    status: Status
    detail: str = ""


def resolve_dirs(
    scope: Scope,
    home: Path | None,
    project_dir: Path | None,
) -> tuple[Path, Path]:
    """``(root, home)``: ``root`` is ``home`` for ``scope="user"``, the project directory otherwise.

    ``home`` defaults to the user's home directory, ``project_dir`` to the current directory.
    """
    home = home or Path.home()
    root = (project_dir or Path.cwd()).resolve() if scope == "project" else home
    return root, home


def is_managed(path: Path, tag: str) -> bool:
    """Whether ``path`` exists and carries ``tag``."""
    return path.exists() and tag in path.read_text("utf-8")


def write_managed(
    agent: str,
    path: Path,
    text: str,
    tag: str,
    file_kind: str,
) -> TargetResult:
    """Write ``text`` to ``path`` unless an unmanaged ``what`` is already there."""
    try:
        if path.exists() and not is_managed(path, tag):
            return TargetResult(
                agent,
                str(path),
                "error",
                f"refusing to overwrite an unmanaged {file_kind}",
            )
        if path.exists() and path.read_text("utf-8") == text:
            return TargetResult(agent, str(path), "unchanged")
        existed = path.exists()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
        return TargetResult(
            agent,
            str(path),
            "updated" if existed else "installed",
        )
    except OSError as exc:
        return TargetResult(agent, str(path), "error", str(exc))


def managed_status(agent: str, path: Path, text: str, tag: str) -> TargetResult:
    """``installed`` if ``path`` holds exactly ``text``, ``outdated`` if it is ours but differs, else ``absent``."""
    if not is_managed(path, tag):
        return TargetResult(agent, str(path), "absent")
    if path.read_text("utf-8") != text:
        return TargetResult(agent, str(path), "outdated")
    return TargetResult(agent, str(path), "installed")


def remove_managed(
    agent: str,
    path: Path,
    tag: str,
    file_kind: str,
    *,
    prune_dir: bool = False,
) -> TargetResult:
    """Delete ``path`` if it is ours. ``prune_dir`` also removes its directory once empty."""
    try:
        if not path.exists():
            return TargetResult(agent, str(path), "absent")
        if not is_managed(path, tag):
            return TargetResult(
                agent,
                str(path),
                "error",
                f"refusing to remove an unmanaged {file_kind}",
            )
        path.unlink()
        if prune_dir and not any(path.parent.iterdir()):
            path.parent.rmdir()
        return TargetResult(agent, str(path), "removed")
    except OSError as exc:
        return TargetResult(agent, str(path), "error", str(exc))
