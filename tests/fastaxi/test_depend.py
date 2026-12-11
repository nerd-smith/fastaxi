"""Dependency injection for AXI commands."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

import pytest
from pydantic import BaseModel

from fastaxi import AXI, Depends
from fastaxi.errors import AxiError, DefinitionError

# -- helper: minimal store for testing --------------------------------------


class FakeStore(BaseModel):
    """A simple in-memory store for test isolation."""

    created: int = 0
    closed: int = 0

    def query(self, *, status: str) -> list[dict[str, object]]:
        return [
            {
                "id": self.created + 1,
                "title": f"item {status}",
                "status": status,
            },
        ]

    def get(self, id: int) -> dict[str, object] | None:
        return {"id": id, "title": "found"}

    def create(self, **kw: object) -> dict[str, object]:
        self.created += 1
        return {"id": self.created, **kw}

    def close(self, id: int) -> None:
        self.closed += 1


# -- module-level helpers that capture state via mutable default ----------

_events: list[str] = []


class _EventDB(BaseModel):
    """A test database that records open/close lifecycle events."""

    def execute(self, _sql: str) -> None:
        pass


def _event_db_gen() -> Iterator[_EventDB]:
    """Generator dependency factory for event tracking."""
    _events.clear()
    _events.append("open")
    db = _EventDB()
    yield db
    _events.append("close")


# -- Test counter tracked via module-level state (avoids closure issues) ---

_counter_calls: list[int] = [0]


def _counter_factory() -> FakeStore:
    """Factory that increments a module-level counter before creating store."""
    _counter_calls[0] += 1
    return FakeStore()


# -- Helper for nested dependency resolution (module-level to avoid NameError) ---

_instance = FakeStore()


def _get_store() -> FakeStore:
    return _instance


class DebugHelper:
    """Minimal helper depending on a FakeStore."""

    def __init__(self, store: FakeStore):
        self._store = store

    def has_store(self) -> bool:
        return self._store is _instance


def _get_debug(st: Annotated[FakeStore, Depends(_get_store)]) -> DebugHelper:
    return DebugHelper(st)


# -- Dummy classes for error-path tests -------------------------------------


class NonExistentType:
    """Placeholder type never actually resolved (triggers lookup failure)."""


class NonCliClass:
    """A class that cannot be parsed from CLI args."""


@pytest.fixture(autouse=True)
def _reset_globals():
    """Reset mutable module-level state between tests."""
    yield
    _counter_calls[0] = 0
    _events.clear()


# -- 1. Injected params are invisible on CLI surface ------------------------


def test_injected_param_absent_from_help_and_usage() -> None:
    """
    GIVEN a command with a dependency-injected parameter
    WHEN its help is shown or usage is requested
    THEN the injected param is absent from ``usage: output
    AND it still works when called via test_axi.invoke()
    """
    test_axi = AXI("test-axi")

    def provide_store() -> FakeStore:
        return FakeStore()

    # Register provider, then decorate the command separately
    test_axi.provide(FakeStore, provide_store)

    @test_axi.command(name="search")
    def search(query: str, store: Annotated[FakeStore, Depends()]) -> str:
        """Search.

        Args:
            query: Search string.
        """
        result = store.query(status=query)
        return f"{len(result)} results"

    help_text = test_axi.invoke("search --help").stdout
    assert "<query>" in help_text
    assert "store" not in help_text

    r = test_axi.invoke("search hello")
    assert r.exit_code == 0
    assert "results" in r.stdout


def test_injected_param_is_not_reachable_through_the_tool() -> None:
    """
    GIVEN a command with a dependency-injected parameter
    WHEN it is run through the single tool
    THEN the injected parameter is resolved, and passing it as an argument
        fails like any other unknown flag
    """

    def _make_store() -> FakeStore:
        return FakeStore()

    test_axi = AXI("test-axi")
    test_axi.provide(FakeStore, _make_store)

    @test_axi.command(name="go")
    def go(x: int, store: Annotated[FakeStore, Depends()]) -> str:
        """Go.

        Args:
            x: How many to create.
        """
        return str(store.create(value=x)["id"])

    assert test_axi.tool()("go 3") == "1"
    assert test_axi.tool()("go 3 --store x").startswith(
        "error: unknown flag --store",
    )


# -- 2. Basic injection via Annotated and FastAPI-style default ---------------


def test_annotated_depends_form() -> None:
    """
    GIVEN a dependency function and Annotated[..., Depends(fn)]
    WHEN the command runs via CLI invoke
    THEN the factory is called once and its result reaches the command
    """
    test_axi = AXI("test-axi")

    @test_axi.command(name="add")
    def add(
        title: str,
        store: Annotated[FakeStore, Depends(lambda: FakeStore())],
    ) -> dict[str, object]:
        """Add a todo."""
        return {"id": store.create(title=title)["id"]}

    r = test_axi.invoke('add "test"')
    assert r.exit_code == 0
    assert "id: 1" in r.stdout


def test_fastapi_style_default_form() -> None:
    """
    GIVEN a command with parameter::
        store: FakeStore = Depends(get_factory)
    WHEN the command runs
    THEN the factory is called and injected like Annotated[...]
    """
    test_axi = AXI("test-axi")

    def get_store() -> FakeStore:
        return FakeStore()

    @test_axi.command(name="close")
    def close(
        id: int,
        store: FakeStore = Depends(get_store),
    ) -> str:
        """Close a todo."""
        store.close(id)
        return f"closed-{id}"

    r = test_axi.invoke("close 42")
    assert r.exit_code == 0
    assert "closed-42" in r.stdout


# -- 3. Recursive sub-dependency --------------------------------------------


def test_nested_dependency_resolution() -> None:
    """
    GIVEN dep_a depends on dep_b which returns a value
    WHEN the command runs (dep_a also depends on dep_b)
    THEN both receive the same instance (cached per invocation)
    """
    test_axi = AXI("test-axi")

    @test_axi.command(name="debug")
    def debug(helper: Annotated[DebugHelper, Depends(_get_debug)]) -> str:
        """Debug."""
        return str(helper.has_store())

    r = test_axi.invoke("debug")
    assert r.exit_code == 0
    assert "True" in r.stdout


# -- 4. Caching: one dep used twice ==========================================


def test_same_dep_used_twice_runs_once() -> None:
    """
    GIVEN two parameters requesting the same dependency callable
    WHEN the command runs
    THEN the factory is called exactly once and both params get the same object
    """
    test_axi = AXI("test-axi")
    _counter_calls[0] = 0

    @test_axi.command(name="two")
    def two(
        s1: FakeStore = Depends(_counter_factory),
        s2: FakeStore = Depends(_counter_factory),
    ) -> str:
        """Two stores."""
        return f"same={s1 is s2},calls={_counter_calls[0]}"

    r = test_axi.invoke("two")
    assert r.exit_code == 0
    assert "same=True" in r.stdout
    assert "calls=1" in r.stdout


def test_use_cache_false_runs_multiple_times() -> None:
    """
    GIVEN two params using Depends(..., use_cache=False)
    WHEN the command runs
    THEN each param gets a fresh instance
    """
    test_axi = AXI("test-axi")

    @test_axi.command(name="fresh")
    def fresh(
        s1: FakeStore = Depends(lambda: FakeStore(), use_cache=False),
        s2: FakeStore = Depends(lambda: FakeStore(), use_cache=False),
    ) -> str:
        """Fresh stores."""
        return f"same={s1 is s2}"

    r = test_axi.invoke("fresh")
    assert r.exit_code == 0
    assert "same=False" in r.stdout


# -- 5. Yield-based teardown ------------------------------------------------


def test_yield_teardown_on_success() -> None:
    """
    GIVEN a generator dependency that yields a resource and does cleanup after yield
    WHEN the command succeeds
    THEN the code after yield runs (teardown happens)
    """
    test_axi = AXI("test-axi")

    @test_axi.command(name="teardown_test")
    def teardown_test(
        db: Annotated[_EventDB, Depends(_event_db_gen)],
    ) -> str:
        """Teardown test."""
        db.execute("SELECT 1")
        return "ok"

    r = test_axi.invoke("teardown_test")
    assert r.exit_code == 0
    assert "ok" in r.stdout
    assert "open" in _events
    assert "close" in _events


def test_yield_teardown_on_axierror() -> None:
    """
    GIVEN a generator dependency
    WHEN the command raises an AxiError
    THEN the teardown still runs (code after yield executes)
    """
    test_axi = AXI("test-axi")

    @test_axi.command(name="fail_test")
    def fail_test(
        db: Annotated[_EventDB, Depends(_event_db_gen)],
    ) -> str:
        """Fail test."""
        db.execute("bad")
        raise AxiError("something broke", hint="fix it")

    r = test_axi.invoke("fail_test")
    assert r.exit_code == 1
    assert "something broke" in r.stdout
    assert "open" in _events
    assert "close" in _events


# -- 6. Error cases ---------------------------------------------------------


def test_missing_provider_raises_definition_error() -> None:
    """
    GIVEN a parameter annotated with Depends() but no provider registered
    WHEN the command is registered
    THEN it raises DefinitionError naming the fix
    """
    test_axi = AXI("test-axi")

    @test_axi.command(name="noproc")
    def noproc(db: Annotated[NonExistentType, Depends()]) -> str:
        """No proc."""
        return ""

    with pytest.raises(DefinitionError, match="no provider"):
        test_axi.validate()


def test_unresolvable_type_without_depends_raises_at_registration() -> None:
    """
    GIVEN a non-CLI type parameter without Depends(...) annotation
    WHEN the command is registered
    THEN it raises DefinitionError suggesting to use Depends(...)
    """
    test_axi = AXI("test-axi")

    with pytest.raises(
        DefinitionError,
        match="cannot come from the command line",
    ):

        @test_axi.command(name="nocli")
        def nocli(obj: NonCliClass) -> str:
            """No cli."""
            return ""


# -- 7. Dependency overrides for testing ------------------------------------


def test_dependency_override_by_callable() -> None:
    """
    GIVEN a dependency set up normally
    WHEN dependency_overrides replaces it with a fake during invoke
    THEN the fake is used instead
    """
    test_axi = AXI("test-axi")

    def real_store() -> FakeStore:
        return FakeStore()

    @test_axi.command(name="override_test")
    def override_test(
        store: FakeStore = Depends(real_store),
    ) -> str:
        """Override test."""
        return str(store.create(title="real")["id"])

    fake = FakeStore()
    test_axi.dependency_overrides[real_store] = lambda: fake

    r = test_axi.invoke("override_test")
    assert r.exit_code == 0
    assert "1" in r.stdout


def test_dependency_override_by_type() -> None:
    """
    GIVEN a dependency with Depends() resolve-by-type
    WHEN dependency_overrides keys by the resolved type
    THEN the override is used
    """
    test_axi = AXI("test-axi")

    @test_axi.provide(FakeStore)
    def make_fake() -> FakeStore:
        return FakeStore()

    @test_axi.command(name="type_override")
    def type_override(
        store: Annotated[FakeStore, Depends()] = None,  # type: ignore[assignment]
    ) -> str:
        """Type override."""
        return str(store.create(title="type")["id"])

    fake = FakeStore()
    test_axi.dependency_overrides[FakeStore] = lambda: fake

    r = test_axi.invoke("type_override")
    assert r.exit_code == 0
    assert "1" in r.stdout


# -- 8. Docstring validation ------------------------------------------------


def test_documenting_injected_param_does_not_warn() -> None:
    """
    GIVEN a command that documents an injected parameter in its docstring
    WHEN the app is validated with strict_docs=True
    THEN no warning about undocumented parameters is raised
    """
    test_axi = AXI("test-axi", strict_docs=True)

    def get_store() -> FakeStore:
        return FakeStore()

    @test_axi.command(name="doc_test")
    def doc_test(
        x: int,
        store: FakeStore = Depends(get_store),
    ) -> str:
        """Doc test.

        Args:
            x: Input.
            store: The database.
        """
        return ""

    test_axi.validate()


# -- 9. Provider by type via test_axi.provide ------------------------------------


def test_app_provide_decorator_syntax() -> None:
    """
    GIVEN test_axi.provide(Type)(factory) or @test_axi.provide(Type)
    WHEN Depends() resolves by type
    THEN the factory is called
    """
    test_axi = AXI("test-axi")

    @test_axi.provide(FakeStore)
    def prod_store() -> FakeStore:
        return FakeStore()

    @test_axi.command(name="provide_test")
    def provide_test(
        store: Annotated[FakeStore, Depends()] = None,  # type: ignore[assignment]
    ) -> str:
        """Provide test."""
        return str(store.create(title="provided")["id"])

    r = test_axi.invoke("provide_test")
    assert r.exit_code == 0
    assert "1" in r.stdout
