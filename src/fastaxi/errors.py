"""Structured errors. All of them are rendered as TOON on stdout."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


class AxiError(Exception):
    """An expected failure. Rendered on stdout; exits with ``code`` (default 1).

    ``help`` should hold complete commands that fix or work around the problem.
    """

    code: int = 1

    def __init__(
        self,
        message: str,
        *,
        hint: str | None = None,
        help: str | Sequence[str] | None = None,
        code: int | None = None,
        **extra: Any,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.hint = hint
        self.help = [help] if isinstance(help, str) else list(help or [])
        self.extra = extra
        if code is not None:
            self.code = code

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {"error": self.message}
        if self.hint:
            data["hint"] = self.hint
        data.update(self.extra)
        if self.help:
            data["help"] = self.help
        return data


class UsageError(AxiError):
    """Bad invocation: unknown flag, missing argument, invalid value. Exits 2."""

    code = 2


class DefinitionError(TypeError):
    """The AXI itself is defined incorrectly (raised at registration time)."""
