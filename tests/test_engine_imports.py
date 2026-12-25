"""The import boundaries inside each package. In `orchestrator` an engine's
module is imported by modules of the same engine and by the composition root
`main` alone. In `sakshi` the client library `sakshi_acp` is imported by one
adapter, which the module `sakshi` alone imports. The libraries `httpx` and
`jwt` are imported by the module `github_app` alone."""

import ast
from pathlib import Path

import pytest

import orchestrator
import sakshi

ORCHESTRATOR = Path(orchestrator.__file__).parent
SAKSHI = Path(sakshi.__file__).parent

# `run_record` is of neither set: the scenario engine reaches it through ports
# alone, and a shared service reads it too.
SCRIPT_ENGINE = frozenset({"pipeline", "agents", "resume", "config"})
SCENARIO_ENGINE = frozenset({
    "scenario_file", "scenario_lookup", "scenario_run", "scenario_settings",
    "role_step", "alert_step", "commands", "task_rounds",
})
COMPOSITION_ROOT = "main"

ENGINES = pytest.mark.parametrize("engine", [SCRIPT_ENGINE, SCENARIO_ENGINE], ids=["script", "scenario"])


def _module_name(folder: Path, path: Path) -> str:
    return ".".join(path.relative_to(folder).with_suffix("").parts)


def _imported_targets(folder: Path, path: Path) -> list[str]:
    """Every full dotted name the file's source imports, a relative one
    resolved, wherever the import stands: at the top, inside a function or
    under `TYPE_CHECKING`."""
    imported: list[str] = []
    package = (folder.name, *path.relative_to(folder).parent.parts)
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            targets = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = list(package[:len(package) - node.level + 1]) if node.level else []
            if node.module:
                base.append(node.module)
            # A name imported from a package may itself be a module of it.
            targets = [".".join((*base, alias.name)) for alias in node.names]
        else:
            continue
        imported.extend(targets)
    return imported


def _imported_modules(folder: Path, path: Path) -> set[str]:
    """The names within the package that the file's source imports."""
    return {
        parts[1]
        for target in _imported_targets(folder, path)
        if (parts := target.split("."))[0] == folder.name and len(parts) > 1
    }


def test_the_client_library_is_imported_by_its_one_adapter_alone():
    importers = sorted(
        _module_name(SAKSHI, path)
        for path in SAKSHI.rglob("*.py")
        if any(target.split(".")[0] == "sakshi_acp" for target in _imported_targets(SAKSHI, path))
    )
    assert importers == ["acp_session"]


@pytest.mark.parametrize("library", ["httpx", "jwt"])
def test_the_app_sign_in_libraries_are_imported_by_one_module_alone(library):
    importers = sorted(
        _module_name(SAKSHI, path)
        for path in SAKSHI.rglob("*.py")
        if any(target.split(".")[0] == library for target in _imported_targets(SAKSHI, path))
    )
    assert importers == ["github_app"]


def test_the_adapter_is_imported_by_sakshi_alone():
    outside = sorted(
        importer
        for path in SAKSHI.rglob("*.py")
        if (importer := _module_name(SAKSHI, path)) != "sakshi"
        and "acp_session" in _imported_modules(SAKSHI, path)
    )
    assert outside == []


def test_the_adapter_is_a_file_of_the_package():
    assert (SAKSHI / "acp_session.py").is_file()


@ENGINES
def test_an_engines_module_is_imported_by_its_own_engine_and_main_alone(engine):
    outside = sorted(
        (importer, imported)
        for path in ORCHESTRATOR.rglob("*.py")
        if (importer := _module_name(ORCHESTRATOR, path)) not in engine and importer != COMPOSITION_ROOT
        for imported in _imported_modules(ORCHESTRATOR, path) & engine
    )
    assert outside == []


@ENGINES
def test_every_listed_engine_module_is_a_file_of_the_package(engine):
    assert sorted(name for name in engine if not (ORCHESTRATOR / f"{name}.py").is_file()) == []
