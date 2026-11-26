"""Docstring parsing via griffe. Imported only for --help and validation."""

from __future__ import annotations

import functools
import inspect
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast


@dataclass
class DocInfo:
    summary: str = ""
    description: str = ""
    params: dict[str, str] = field(default_factory=dict)
    examples: list[str] = field(default_factory=list)


@functools.cache
def parse_docstring(fn: Callable[..., Any]) -> DocInfo:
    doc = inspect.getdoc(fn)
    if not doc:
        return DocInfo()

    import griffe

    # griffe logs warnings such as "no type annotation for parameter"; we
    # validate parameters ourselves, so keep its logger quiet while parsing.
    logger = logging.getLogger("griffe")
    previous = logger.level
    logger.setLevel(logging.CRITICAL)
    try:
        # "max_sections" tries each style and keeps the richest parse; the default
        # heuristics miss Sphinx-style ":param x:" docstrings.
        _style, sections = griffe.infer_docstring_style(griffe.Docstring(doc), method="max_sections")
        if sections is None:
            sections = griffe.Docstring(doc, parser="google").parse()
    finally:
        logger.setLevel(previous)

    info = DocInfo()
    texts: list[str] = []
    for section in sections:
        if isinstance(section, griffe.DocstringSectionText):
            texts.append(section.value.strip())
        elif isinstance(section, (griffe.DocstringSectionParameters, griffe.DocstringSectionOtherParameters)):
            for p in section.value:
                info.params[p.name] = " ".join(p.description.split())
        elif isinstance(section, griffe.DocstringSectionExamples):
            # griffe annotates the first element with a Literal of enum members that
            # type checkers cannot resolve; only the text matters here.
            for _sub_kind, text in cast("list[tuple[object, str]]", section.value):
                info.examples.extend(line.strip() for line in text.splitlines() if line.strip())

    body = "\n\n".join(t for t in texts if t)
    summary, _, description = body.partition("\n\n")
    info.summary = " ".join(summary.split())
    info.description = description.strip()
    return info
