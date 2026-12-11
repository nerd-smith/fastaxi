# Dependency Injection

Resolve complex dependencies (databases, caches, config objects) automatically instead of parsing them from command-line arguments.

## The core idea

Use ``Depends()`` to mark parameters whose values come from factory functions rather than CLI flags:

```python
from typing import Annotated
from fastaxi import AXI, Depends

todo_axi = AXI("todo_axi")


def get_db() -> Db:
    return Db.connect()


@todo_axi.command(name="search")
def search(query: str, db: Annotated[Db, Depends(get_db)]) -> list[Result]:
    """Search records."""
    return db.query(query)
```

The ``query`` parameter is a normal CLI flag; ``db`` is injected at runtime. It doesn't appear in help or usage.

## Three forms

### 1. Explicit callable via ``Annotated``

```python
def get_config() -> Config:
    return Config.from_env()


@todo_axi.command()
def deploy(config: Annotated[Config, Depends(get_config)]) -> dict:
    """Deploy the project."""
    ...
```

### 2. FastAPI-style default

```python
def make_cache() -> Cache:
    return Cache(ttl=300)


@todo_axi.command()
def prefetch(key: str, cache: Cache = Depends(make_cache)) -> None:
    """Pre-fetch data."""
    ...
```

The parameter type hint and default both provide enough information — you don't need ``Annotated``.

### 3. Resolve by type via ``todo_axi.provide()``

Register a provider once for the whole app:

```python
@todo_axi.provide(Db)
def prod_db() -> Db:
    return Db.connect(host="primary", port=5432)


@todo_axi.command()
def migrate(sql: str, db: Annotated[Db, Depends()] = None) -> dict:
    """Run a migration. Resolves ``Db`` from providers."""
    ...
```

When ``Depends()`` has no callable argument, fastaxi looks up the parameter's type in the registered providers. Use ``=None`` so the parser treats it as a non-positional param.

## Caching

By default each factory runs **once per invocation** regardless of how many parameters request it:

```python
@todo_axi.command()
def process(
    reader: Stream = Depends(build_reader),
    writer: Stream = Depends(build_reader),  # same factory → same instance
) -> int:
    """Process with cached stream."""
    assert reader is writer  # True — one call, two params
```

Set ``use_cache=False`` to force a fresh instance every time:

```python
def make_session() -> Session:
    return Session()


@todo_axi.command()
def run_two(s1: Session = Depends(make_session, use_cache=False)) -> None:
    """Fresh session per param."""
    ...
```

## Teardown with generators

Make your dependency a generator that yields the value and cleans up after:

```python
@contextmanager
def get_db():
    db = connect()
    try:
        yield db
    finally:
        db.close()


@todo_axi.command()
def query(db: Annotated[Db, Depends(get_db)]) -> list[Row]:
    """Query with automatic cleanup."""
    return db.fetch()
```

Teardown runs on both success and error paths. The code after ``yield`` always executes.

## Overriding for testing

A test that calls the command function directly just passes the dependency as an
argument — see [Testing](testing.md). Overrides are for runs that go through the
CLI, or for dependencies resolved several levels down.

Replace any dependency during a test run:

```python
def real_store() -> Store:
    return ProductionStore()


# In production:
store: Store = Depends(real_store)

# In tests:
fake = FakeStore()
todo_axi.dependency_overrides[real_store] = lambda: fake
```

Override keys are lookup by **callable identity** first, then by **type**:

```python
# By callable
todo_axi.dependency_overrides[real_store] = lambda: fake

# By type
todo_axi.dependency_overrides[Store] = lambda: fake
```

## Validation

fastaxi checks providers at validation time. A missing provider raises ``DefinitionError`` before the tool runs:

```
$ todo_axi search hello
error: "db": no provider for Db; use Depends(getter) or todo_axi.provide(Db)
exit: 1
```

See also: [Testing](testing.md), [Building AXIs](building-axis.md).
