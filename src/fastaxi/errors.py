from __future__ import annotations

import difflib
from collections.abc import Iterable, Sequence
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
        """The error as data for output: ``error``, ``hint``, any extra keys, then ``help``."""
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


def did_you_mean(word: str, options: Iterable[str]) -> str | None:
    """A ``"did you mean X?"`` hint for the closest of ``options``, or None."""
    close = difflib.get_close_matches(word, list(options), n=1)
    return f"did you mean {close[0]}?" if close else None
