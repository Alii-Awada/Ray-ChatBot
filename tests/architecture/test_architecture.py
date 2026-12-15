"""Enforce the layered architecture on the platform's core code.

Each layer is one top-level folder of the repository (and one top-level Python package),
split into one module per bounded context (``<layer>/<context>.py``).
Dependencies point Presentation -> Application -> Domain <- Infrastructure:

presentation    <- user interaction and input collection (``http``, ``cli``): application
                   and presentation only; never domain or infrastructure
application     <- orchestration of workflows and use cases: domain and application only
domain          <- core rules, logic and data integrity: domain only, no I/O libraries
infrastructure  <- database, external APIs, configuration and dependency injection: domain,
                   application and infrastructure; never presentation

The layers never import the services or the tests. The services hold only the process entry points
(``app/main.py``, ``ingestion/__main__.py``), the only code that joins infrastructure's
dependency injection to presentation.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LAYERS = ("presentation", "application", "domain", "infrastructure")
# Libraries that tie code to I/O or a framework; they belong in infrastructure only
# (presentation may use the web framework it serves).
IO_LIBS = {
    "asyncpg",
    "pgvector",
    "httpx",
    "bs4",
    "jwt",
    "yaml",
    "numpy",
    "pydantic_settings",
    "fastapi",
    "uvicorn",
    "starlette",
    "requests",
    "aiohttp",
    "redis",
    "openai",
}
FRAMEWORK_LIBS = {"fastapi"}
# Standard-library modules that do network/process/database I/O or load code at runtime
# (plugin discovery); matched by module prefix, infrastructure only.
STDLIB_IO = ("importlib", "socket", "subprocess", "sqlite3", "urllib.request", "http.client")
ALLOWED = {
    "presentation": {"application", "presentation"},
    "application": {"domain", "application"},
    "domain": {"domain"},
    "infrastructure": {"domain", "application", "infrastructure"},
}
COMPOSITION_ROOTS = {
    REPO / "services" / "chat-api" / "app": {"__init__.py", "main.py"},
    REPO / "services" / "ingestion-worker" / "ingestion": {"__init__.py", "__main__.py"},
}


def _layer(module: str) -> str | None:
    root = module.split(".")[0]
    return root if root in LAYERS else None


def _imports(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    out: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            out.append((node.lineno, node.module))
        elif isinstance(node, ast.ImportFrom) and node.level:
            out.append((node.lineno, "<relative>"))
        elif isinstance(node, ast.Import):
            out.extend((node.lineno, a.name) for a in node.names)
    return out


def _core_files() -> list[Path]:
    return sorted(p for layer in LAYERS for p in (REPO / layer).rglob("*.py"))


def _rel(p: Path) -> str:
    return p.relative_to(REPO).as_posix()


def test_repo_root_holds_exactly_the_four_layer_packages() -> None:
    for layer in LAYERS:
        assert (REPO / layer / "__init__.py").is_file(), f"missing layer folder {layer}/"
    packages = {p.parent.name for p in REPO.glob("*/__init__.py")}
    assert packages == set(LAYERS), f"top-level packages besides the layers: {packages}"
    stray = [p.name for p in REPO.glob("*.py") if p.name != "conftest.py"]
    assert not stray, f"modules outside a layer folder: {stray}"


def test_one_module_per_layer_and_context() -> None:
    """Each layer holds one module per bounded context (``<layer>/<context>.py``)."""
    expected = {
        "presentation": {"http", "cli"},
        "application": set(CONTEXTS),
        "domain": set(CONTEXTS) - {"shared"},
        "infrastructure": set(CONTEXTS) | {"configuration", "dependency_injection"},
    }
    for layer, contexts in expected.items():
        modules = {p.stem for p in (REPO / layer).glob("*.py")} - {"__init__"}
        assert modules == contexts, f"{layer}/: expected {sorted(contexts)}, got {sorted(modules)}"
        subpackages = [p.name for p in (REPO / layer).iterdir() if (p / "__init__.py").exists()]
        assert not subpackages, f"{layer}/ has subpackages: {subpackages}"


@pytest.mark.parametrize("path", _core_files(), ids=_rel)
def test_layer_dependencies(path: Path) -> None:
    own = path.relative_to(REPO).parts[0]
    assert own in LAYERS
    violations = []
    for line, module in _imports(path):
        root = module.split(".")[0]
        if module == "<relative>":
            violations.append(f"L{line}: relative import; use absolute <layer>.<context> paths")
        elif root in {"app", "ingestion", "tests"}:
            violations.append(f"L{line}: layer imports entry point or test module {module}")
        elif root in IO_LIBS and own != "infrastructure":
            if not (own == "presentation" and root in FRAMEWORK_LIBS):
                violations.append(f"L{line}: {own} layer imports I/O library {module}")
        elif own != "infrastructure" and any(
            module == m or module.startswith(f"{m}.") for m in STDLIB_IO
        ):
            violations.append(f"L{line}: {own} layer imports stdlib I/O module {module}")
        elif root in LAYERS:
            target = _layer(module)
            if target not in ALLOWED[own]:
                violations.append(f"L{line}: {own} layer imports {target} module {module}")
    assert not violations, "\n".join(violations)


@pytest.mark.parametrize("folder", COMPOSITION_ROOTS, ids=lambda p: p.relative_to(REPO).as_posix())
def test_services_hold_only_composition_roots(folder: Path) -> None:
    modules = {p.name for p in folder.rglob("*.py")}
    extra = modules - COMPOSITION_ROOTS[folder]
    assert not extra, f"move these into a <layer>/ folder: {sorted(extra)}"


def test_tests_are_organised_by_architectural_boundary() -> None:
    tests = Path(__file__).resolve().parents[1]
    kinds = {p.name for p in tests.iterdir() if p.is_dir() and p.name != "__pycache__"}
    assert {"unit", "integration", "presentation", "architecture"} <= kinds
    stray = [p.name for p in tests.glob("test_*.py")]
    assert not stray, f"put these tests under unit/, integration/ or presentation/: {stray}"


# ---- Module graph: cycles, bounded contexts, composition roots ------------------------------

CONTEXTS = ("commerce", "conversation", "knowledge", "llm", "skills", "tenancy", "shared")
# Cross-context imports allowed inside application and domain (``layer.context`` ->
# ``layer.context``). Imports of a ``shared`` context are always allowed. Anything else is a new
# coupling between bounded contexts and needs a deliberate decision (and an update here).
CROSS_CONTEXT_ALLOWED = {
    ("application.conversation", "application.llm"),
    ("application.conversation", "application.skills"),
    ("application.conversation", "application.tenancy"),
    ("application.conversation", "domain.llm"),
    ("application.conversation", "domain.skills"),
    ("application.conversation", "domain.tenancy"),
    ("application.knowledge", "domain.tenancy"),
    ("domain.conversation", "domain.skills"),
    ("domain.knowledge", "domain.tenancy"),
}
# Infrastructure packages that wire everything together; only the entry points may import them.
WIRING = ("infrastructure.dependency_injection", "infrastructure.configuration")
ENTRY_POINT_IMPORTS = (
    "infrastructure.dependency_injection",
    "infrastructure.configuration",
    "infrastructure.shared",
    "presentation",
)


def _module_name(path: Path) -> str:
    name = ".".join(path.relative_to(REPO).with_suffix("").parts)
    return name.removesuffix(".__init__")


def _layer_imports() -> dict[str, list[tuple[int, str]]]:
    out = {}
    for path in _core_files():
        out[_module_name(path)] = [
            (line, m) for line, m in _imports(path) if m.split(".")[0] in LAYERS
        ]
    return out


def _context(module: str) -> str | None:
    parts = module.split(".")
    return f"{parts[0]}.{parts[1]}" if len(parts) > 1 else None


def _within(module: str, package: str) -> bool:
    return module == package or module.startswith(f"{package}.")


def test_no_import_cycles() -> None:
    imports = _layer_imports()
    modules = set(imports)

    def resolve(name: str) -> str | None:
        while name and name not in modules:
            name = name.rpartition(".")[0]
        return name or None

    graph = {
        m: {t for _, i in targets if (t := resolve(i)) and t != m} for m, targets in imports.items()
    }
    # Tarjan's strongly connected components; any component with more than one module is a cycle.
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    cycles: list[list[str]] = []

    def visit(v: str) -> None:
        index[v] = low[v] = len(index)
        stack.append(v)
        on_stack.add(v)
        for w in graph.get(v, ()):
            if w not in index:
                visit(w)
                low[v] = min(low[v], low[w])
            elif w in on_stack:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            component = []
            while True:
                w = stack.pop()
                on_stack.discard(w)
                component.append(w)
                if w == v:
                    break
            if len(component) > 1:
                cycles.append(sorted(component))

    for module in sorted(graph):
        if module not in index:
            visit(module)
    assert not cycles, f"import cycles: {cycles}"


def test_bounded_contexts_only_use_allowed_cross_context_imports() -> None:
    violations = []
    for module, targets in _layer_imports().items():
        own = _context(module)
        if own is None or not own.startswith(("application.", "domain.")):
            continue
        for line, target in targets:
            other = _context(target)
            if other is None or other.split(".")[1] == own.split(".")[1]:
                continue
            if other.endswith(".shared"):
                continue
            if (own, other) not in CROSS_CONTEXT_ALLOWED:
                violations.append(f"{module} L{line}: {own} -> {other} ({target})")
    assert not violations, "new cross-context coupling:\n" + "\n".join(violations)


def test_shared_contexts_depend_on_no_other_context() -> None:
    violations = []
    for module, targets in _layer_imports().items():
        own = _context(module)
        if own is None or not own.endswith(".shared"):
            continue
        for line, target in targets:
            other = _context(target)
            if other and other.split(".")[1] in CONTEXTS and not other.endswith(".shared"):
                violations.append(f"{module} L{line}: imports {target}")
    assert not violations, "\n".join(violations)


def test_infrastructure_contexts_are_isolated() -> None:
    """An adapter uses its own context and ``shared``; only dependency injection joins them."""
    violations = []
    for module, targets in _layer_imports().items():
        own = _context(module)
        if own is None or not own.startswith("infrastructure.") or _within(module, WIRING[0]):
            continue
        for line, target in targets:
            other = _context(target)
            if not other or not other.startswith("infrastructure."):
                continue
            if other in {own, "infrastructure.shared"}:
                continue
            if own == "infrastructure.shared" or other not in WIRING:
                violations.append(f"{module} L{line}: imports {target}")
            else:
                violations.append(f"{module} L{line}: only entry points may import {target}")
    assert not violations, "\n".join(violations)


def test_only_entry_points_use_wiring() -> None:
    violations = [
        f"{module} L{line}: imports {target}"
        for module, targets in _layer_imports().items()
        if not _within(module, WIRING[0])
        for line, target in targets
        if any(_within(target, w) for w in WIRING)
        and not (_within(module, WIRING[1]) and _within(target, WIRING[1]))
    ]
    assert not violations, "\n".join(violations)


@pytest.mark.parametrize("folder", COMPOSITION_ROOTS, ids=lambda p: p.relative_to(REPO).as_posix())
def test_entry_points_import_only_wiring_and_presentation(folder: Path) -> None:
    violations = []
    for path in folder.rglob("*.py"):
        for line, module in _imports(path):
            if module.split(".")[0] not in LAYERS:
                continue
            if not any(_within(module, allowed) for allowed in ENTRY_POINT_IMPORTS):
                violations.append(f"{path.name} L{line}: imports {module}")
    assert not violations, "\n".join(violations)
