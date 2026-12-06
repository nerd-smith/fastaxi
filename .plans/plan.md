All 7 steps complete.

My original implementation plan was in my response to the approved scope question. Here it is, summarized:

---

## Implementation Plan (Approved)

### Step 1 — `src/fastaxi/markers.py` — the marker ✅ Done

- Added `Injection` dataclass + `Depends()` function
- Updated module docstring with DI examples

### Step 2 — `src/fastaxi/params.py` — split CLI vs injected params ✅ Done

- `build_params(fn, where)` now returns `(cli_specs, dep_specs)` tuple
- `_clean_annotation()` strips `Injection` from `Annotated` metadata
- `_find_injection()` detects `Annotated[..., Depends(...)]` and FastAPI-style defaults
- Guard rail: eager `TypeAdapter` on non-CLI types → `DefinitionError`

### Step 3 — `src/fastaxi/depend.py` — new dependency resolver ✅ Done

- `Scope` class: providers, cache, teardown, cycle detection
- `aresolve()`: async resolution with recursive sub-dependencies
- Generator deps via `contextmanager` / `asynccontextmanager`
- `_collect_dep_spec_for_fn()`: extract injected params from any callable
- Override lookup: by callable identity then by type

### Step 4 — `src/fastaxi/axi.py` — wiring ✅ Done

- `Command.__init__` destructures `(params, dependencies)` from `build_params`
- `Command.invoke`/`ainvoke` → dispatches to `_arun()` when there are dependencies
- `AXI.__init__` adds `_providers`, `dependency_overrides`
- `AXI.provide()` registers providers by type
- `AXI.check()` includes injected param names in validation set

### Step 5 — Tests ✅ Done

- Fixed `FakeStore` and `_EventDB` to inherit from `BaseModel`
- Moved helper classes/functions to module level to avoid `NameError` in `get_type_hints`
- Updated assertion strings to match TOON output format
- Added provider validation at registration time (`AXI.check()`)

### Step 6 — Docs ✅ Done

- New `docs/dependencies.md`
- Update `mkdocs.yml` nav
- Cross-links in `index.md`, `building-axis.md`, `testing.md`
- `docs/reference.md` entries for `Depends`, `provide`, `dependency_overrides`

### Step 7 — Changelog ✅ Done

- `CHANGELOG.md`: `## [Unreleased]` → Added: dependency injection

---

__Where we left off:__ Steps 1–4 implemented and 61 baseline tests pass. Step 5 tests were written but need fixing (`FakeStore` classes should inherit from `BaseModel`). Steps 6–7 remain undone.


__Progress update:__ All 15 dependency injection tests pass. Full suite: 76 tests pass. Generator teardown fixed (proper ExitStack handling). Provider validation added to AXI.check().

__All steps complete.__ Dependency injection is fully implemented with tests (15), docs (dependencies.md + cross-links), and changelog entry.
