"""Dependency injection resolution for AXI commands.

Provides per-invocation scope management with recursive sub-dependencies,
per-invocation caching, yield-based teardown, async support, and cycle detection.
"""

from __future__ import annotations

import contextlib
import inspect
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any, get_type_hints

from ._typing import strip_optional
from .errors import AxiError, DefinitionError
from .params import DepSpec, find_injection
from .params import clean_annotation as _clean

if TYPE_CHECKING:
    from .axi import AXI


def _collect_dep_spec_for_fn(
    fn: Callable[..., Any],
    where: str = "",
) -> list[DepSpec]:
    """Extract DepSpec entries from *fn*'s signature for recursive resolution."""
    from pydantic import PydanticSchemaGenerationError, TypeAdapter

    try:
        type_hints = get_type_hints(fn, include_extras=True)
    except NameError as exc:
        raise DefinitionError(
            f"{where}: cannot resolve type hints ({exc})",
        ) from exc

    specs: list[DepSpec] = []
    for param in inspect.signature(fn).parameters.values():
        raw_annotation = type_hints.get(param.name, str)
        annotation, _metadata = _clean(raw_annotation)
        default = param.default

        injection = find_injection(annotation, default)
        if injection is not None:
            stripped = strip_optional(annotation)
            try:
                TypeAdapter(stripped)
            except (TypeError, PydanticSchemaGenerationError) as exc:
                raise DefinitionError(
                    f"{where}: parameter {param.name!r} ({stripped}) cannot come "
                    f"from the command line; use Depends(...)",
                ) from exc
            specs.append(DepSpec(param.name, stripped, injection))

    return specs


class Scope:
    """One dependency scope per invocation: providers, cache, teardown, cycles."""

    def __init__(
        self,
        app: AXI,
        stack: contextlib.AsyncExitStack | contextlib.ExitStack,
    ) -> None:
        self._app = app
        # Typed as Any because the sync/async entry points differ by stack type;
        # at runtime this is always an AsyncExitStack (see axi._arun).
        self._stack: Any = stack
        self._cache: dict[int, tuple[Any, bool]] = {}
        self._chain: list[Callable[..., Any]] = []

    # -- public API --------------------------------------------------------

    def resolve(self, specs: Sequence[DepSpec]) -> dict[str, Any]:
        """Resolve all dependencies synchronously; return mapped values."""
        result: dict[str, Any] = {}
        for spec in specs:
            try:
                result[spec.name] = self._resolve_one(spec)
            except DefinitionError:
                raise
            except Exception as exc:
                raise AxiError(
                    f"dependency {self._dep_name(spec)}: {exc}",
                ) from exc
        return result

    async def aresolve(self, specs: Sequence[DepSpec]) -> dict[str, Any]:
        """Resolve all dependencies asynchronously; return mapped values."""
        result: dict[str, Any] = {}
        for spec in specs:
            try:
                result[spec.name] = await self._aresolve_one(spec)
            except DefinitionError:
                raise
            except Exception as exc:
                raise AxiError(
                    f"dependency {self._dep_name(spec)}: {exc}",
                ) from exc
        return result

    # -- single-value resolution -------------------------------------------

    def _resolve_one(self, spec: DepSpec) -> Any:
        """Resolve one dependency (sync path)."""
        callable_key = self._key(spec)
        cached_val, _ = self._cache.get(id(callable_key), (None, False))
        if cached_val is not None and spec.injection.use_cache:
            return cached_val

        if callable_key in self._chain:
            chain_str = " -> ".join(self._name(c) for c in self._chain)
            raise DefinitionError(
                f"{spec.name!r}: dependency cycle ({chain_str} -> {self._name(callable_key)})",
            )
        self._chain.append(callable_key)
        try:
            fn = self._lookup(spec)
            deps = _collect_dep_spec_for_fn(fn, where="")
            kwargs = self.resolve(deps)
            val: Any
            if inspect.isgeneratorfunction(fn):
                cm = contextlib.contextmanager(fn)  # type: ignore[call-overload]
                val = self._stack.enter_context(cm(**kwargs))
            elif inspect.isasyncgenfunction(fn):
                acm = contextlib.asynccontextmanager(fn)  # type: ignore[call-overload]
                val = self._stack.enter_async_context(acm(**kwargs))
            else:
                val = fn(**kwargs)
                if inspect.isgenerator(val):
                    cm2 = contextlib.contextmanager(val)  # type: ignore[call-overload]
                    val = self._stack.enter_context(cm2())
                elif inspect.isasyncgen(val):
                    acm2 = contextlib.asynccontextmanager(val)  # type: ignore[call-overload]
                    val = self._stack.enter_async_context(acm2())
            if spec.injection.use_cache:
                self._cache[id(callable_key)] = (val, False)
            return val
        finally:
            self._chain.pop()

    async def _aresolve_one(self, spec: DepSpec) -> Any:
        """Resolve one dependency (async path)."""
        callable_key = self._key(spec)
        cached_val, _ = self._cache.get(id(callable_key), (None, False))
        if cached_val is not None and spec.injection.use_cache:
            return cached_val

        if callable_key in self._chain:
            chain_str = " -> ".join(self._name(c) for c in self._chain)
            raise DefinitionError(
                f"{spec.name!r}: dependency cycle ({chain_str} -> {self._name(callable_key)})",
            )
        self._chain.append(callable_key)
        try:
            fn = self._lookup(spec)
            deps = _collect_dep_spec_for_fn(fn, where="")
            kwargs = await self.aresolve(deps)
            val: Any
            if inspect.isasyncgenfunction(fn):
                acm = contextlib.asynccontextmanager(fn)  # type: ignore[call-overload]
                val = await self._stack.enter_async_context(acm(**kwargs))
            elif inspect.isgeneratorfunction(fn):
                cm = contextlib.contextmanager(fn)  # type: ignore[call-overload]
                val = self._stack.enter_context(cm(**kwargs))
            else:
                val = fn(**kwargs)
                if inspect.isawaitable(val):
                    val = await val
                if inspect.isasyncgen(val):
                    acm2 = contextlib.asynccontextmanager(val)  # type: ignore[call-overload]
                    val = await self._stack.enter_async_context(acm2())
                elif inspect.isgenerator(val):
                    cm2 = contextlib.contextmanager(val)  # type: ignore[call-overload]
                    val = self._stack.enter_context(cm2())
            if spec.injection.use_cache:
                self._cache[id(callable_key)] = (val, False)
            return val
        finally:
            self._chain.pop()

    # -- lookup & helpers --------------------------------------------------

    def _lookup(self, spec: DepSpec) -> Callable[..., Any]:
        """Find the actual callable for this dependency specification."""
        dep_fn = spec.injection.dependency
        overrides: dict[Any, Callable[..., Any]] = (
            self._app.dependency_overrides
        )
        if dep_fn and dep_fn in overrides:
            return overrides[dep_fn]
        if spec.annotation in overrides:
            return overrides[spec.annotation]
        if dep_fn:
            return dep_fn
        providers: dict[Any, Callable[..., Any]] = self._app._providers  # type: ignore[reportPrivateUsage]
        if spec.annotation in providers:
            return providers[spec.annotation]
        raise DefinitionError(
            f"{spec.name!r}: no provider for {self._name(spec.annotation)}; "
            f"use Depends(...) or app.provide()",
        )

    @staticmethod
    def _key(spec: DepSpec) -> Any:
        """Cache/chain key for a spec (the dependency callable or the type)."""
        return spec.injection.dependency or spec.annotation

    @staticmethod
    def _name(obj: Any) -> str:
        """Human-readable name for error messages."""
        return getattr(obj, "__name__", repr(obj))

    def _dep_name(self, spec: DepSpec) -> str:
        """Name of the dependency callable (or annotation) for error messages."""
        dep = spec.injection.dependency
        if dep is not None:
            return self._name(dep)
        return self._name(spec.annotation)
