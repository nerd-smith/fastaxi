"""fastaxi: build AXI (Agent eXperience Interface) CLIs from typed Python functions."""

from .axi import AXI, Command, Group, Result
from .errors import AxiError, DefinitionError, UsageError
from .markers import Arg, Default, Depends, Flag, Injection, Truncate
from .response import Response

__all__ = [
    "AXI",
    "Arg",
    "AxiError",
    "Command",
    "Default",
    "DefinitionError",
    "Depends",
    "Flag",
    "Group",
    "Injection",
    "Response",
    "Result",
    "Truncate",
    "UsageError",
]
