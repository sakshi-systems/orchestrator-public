"""The two engines stand apart: an engine's module is imported by modules of the
same engine and by the composition root `main` alone."""

import ast
from pathlib import Path

import pytest

import orchestrator

PACKAGE = Path(orchestrator.__file__).parent

# `run_record` is of neither set: the scenario engine reaches it through ports
# alone, and a shared service reads it too.
SCRIPT_ENGINE = frozenset({"pipeline", "agents", "resume", "config"})
SCENARIO_ENGINE = frozenset({
    "scenario_file", "scenario_lookup", "scenario_run", "scenario_settings",
    "role_step", "alert_step", "commands", "task_rounds",
})
COMPOSITION_ROOT = "main"

ENGINES = pytest.mark.parametrize("engine", [SCRIPT_ENGINE, SCENARIO_ENGINE], ids=["script", "scenario"])


def _module_name(path: Path) -> str:
    return ".".join(path.relative_to(PACKAGE).with_suffix("").parts)


def _imported_modules(path: Path) -> set[str]:
    """The names within the package that the file's source imports, wherever
    the import stands: at the top, inside a function or under `TYPE_CHECKING`."""
    imported: set[str] = set()
    package = ("orchestrator", *path.relative_to(PACKAGE).parent.parts)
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
        for target in targets:
            parts = target.split(".")
            if parts[0] == "orchestrator" and len(parts) > 1:
                imported.add(parts[1])
    return imported


@ENGINES
def test_an_engines_module_is_imported_by_its_own_engine_and_main_alone(engine):
    outside = sorted(
        (importer, imported)
        for path in PACKAGE.rglob("*.py")
        if (importer := _module_name(path)) not in engine and importer != COMPOSITION_ROOT
        for imported in _imported_modules(path) & engine
    )
    assert outside == []


@ENGINES
def test_every_listed_engine_module_is_a_file_of_the_package(engine):
    assert sorted(name for name in engine if not (PACKAGE / f"{name}.py").is_file()) == []
