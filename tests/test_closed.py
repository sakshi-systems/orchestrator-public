"""The `closed` command over a built project tree: the printed object whole, a
project with no roadmap, and a roadmap that cannot be read beside ones that
can, which leaves nothing printed."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from orchestrator.surface import install_surface, write_surface
from tests.conftest import git_environment
from tests.run_tree import build

REPO = Path(__file__).resolve().parents[1]

# Two closed phases, of five lines and of three, with an open one between.
ALICE_ROADMAP = """# Alice's roadmap

## Phase 4 — the first closed door

- [x] **4.1 — Iota** — done

---PR---
## Phase 5 — the open door

- [ ] **5.1 — Kappa** — open

## Phase 6 — the last closed door

- [x] **6.1 — Lambda** — done
"""


def _closed(project: Path) -> subprocess.CompletedProcess[bytes]:
    """Run `closed` as a client runs it, with the machine's base the built tree
    carries and git's configuration files silenced."""
    environment = git_environment()
    environment["ORCHESTRATOR_CONFIG"] = str(project.parent / "base.json")
    return subprocess.run(
        [sys.executable, "-m", "orchestrator.main", "closed", "--project-dir", str(project)],
        cwd=REPO, env=environment, capture_output=True,
    )


def _project(tmp_path: Path) -> Path:
    project = build(tmp_path)
    write_surface(project, install_surface())
    return project


def _printed(expected: dict) -> bytes:
    return (json.dumps(expected, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _nothing_closed(name: str) -> dict:
    return {"roadmap": name, "lines": 0, "phases": []}


def test_the_printed_object_holds_every_roadmap_in_the_order_of_their_names(tmp_path):
    project = _project(tmp_path)
    (project / ".ai-factory" / "roadmaps" / "alice.md").write_text(ALICE_ROADMAP, encoding="utf-8")

    result = _closed(project)

    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == _printed({
        "version": 5,
        "roadmaps": [
            {
                "roadmap": "alice",
                "lines": 8,
                "phases": [
                    {"phase": 4, "title": "Phase 4 — the first closed door"},
                    {"phase": 6, "title": "Phase 6 — the last closed door"},
                ],
            },
            _nothing_closed("dana"),
            _nothing_closed("named"),
        ],
    })


def test_a_left_over_roadmap_md_is_not_listed(tmp_path):
    project = _project(tmp_path)
    (project / ".ai-factory" / "ROADMAP.md").write_text(ALICE_ROADMAP, encoding="utf-8")

    result = _closed(project)

    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == _printed({"version": 5, "roadmaps": [_nothing_closed("dana"), _nothing_closed("named")]})


def test_a_project_with_no_roadmap_gives_an_empty_list(tmp_path):
    project = _project(tmp_path)
    factory = project / ".ai-factory"
    (factory / "roadmaps" / "dana.md").unlink()
    (factory / "roadmaps" / "named.md").unlink()
    (factory / "roadmaps").rmdir()

    result = _closed(project)

    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == _printed({"version": 5, "roadmaps": []})


def test_a_roadmap_that_is_not_utf_8_beside_readable_ones_prints_nothing(tmp_path):
    project = _project(tmp_path)
    (project / ".ai-factory" / "roadmaps" / "zed.md").write_bytes(b"\xff\xfe\n")

    result = _closed(project)

    assert result.returncode == 1
    assert result.stdout == b""
