"""The `show` command over a built project tree: what the orchestrator holds
for a task and for a phase, printed as versioned JSON, compared byte for
byte, and the refusals' lines and status."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from orchestrator.roadmap import parse_roadmap
from orchestrator.surface import install_surface, write_surface
from tests.conftest import git_environment
from tests.run_tree import build

REPO = Path(__file__).resolve().parents[1]

ALPHA = r"""{
  "version": 4,
  "scope": "task",
  "roadmap": "ROADMAP",
  "task": {
    "address": "1.1",
    "title": "1.1 — Alpha",
    "state": "done"
  },
  "steps": [
    {
      "step": "plan",
      "rounds": [
        {
          "round": 1,
          "text": "# Plan: 1.1 — Alpha\n\nLay the greeting at the door.\n\n## Steps\n\n1. Write the greeting module.\n"
        }
      ]
    },
    {
      "step": "plan-review",
      "rounds": [
        {
          "round": 1,
          "text": "The plan names its steps and the module they touch.\n\nPLAN_REVIEW_PASS\n"
        },
        {
          "round": 2,
          "text": "An earlier attempt of this task stopped here once.\n\n## Deferred observations\n\n- Affects: unknown — The greeting module holds no word of the licence its helper wraps. [dismissed]\n- Affects: Phase 2 — The doorway's width is a later phase's own concern. [promoted → .ai-factory/ROADMAP.md]\n\n## Escalation\n\n- A leftover stop the resumed task walked past.\n\nESCALATION\n"
        }
      ]
    },
    {
      "step": "implement",
      "rounds": [
        {
          "round": 1,
          "text": "Implemented the greeting module and its test.\n\nDEVIATION: nothing — the plan held as written.\n"
        }
      ]
    },
    {
      "step": "review",
      "rounds": [
        {
          "round": 1,
          "text": "No findings.\n\n## Deferred observations\n\n- Affects: .ai-factory/specs/trickster77777/0288-deferred-observations-are-read-as-entries-with-dispositions.md — The reading joins an entry by its affects and its text only, where the skills joined them by gist.\n  A remark reworded in a later review is another entry.\n- Affects: unknown — The greeting module holds no word of the licence its helper wraps.\n\nREVIEW_PASS\n"
        }
      ]
    }
  ],
  "escalation": null,
  "observations": [
    {
      "entry": "d1d68a294e0dcd71f5634cbf2ef9006874c82ef6f471e09598ac435a0affaa9b",
      "affects": "unknown",
      "text": "The greeting module holds no word of the licence its helper wraps.",
      "sources": [
        {
          "step": "plan-review",
          "round": 2
        },
        {
          "step": "review",
          "round": 1
        }
      ],
      "disposition": {
        "kind": "dismissed"
      }
    },
    {
      "entry": "14ff5da6375ce8c769aca277560f8a6dd75ec572121edc0e2d43adc17d2e9c43",
      "affects": "Phase 2",
      "text": "The doorway's width is a later phase's own concern.",
      "sources": [
        {
          "step": "plan-review",
          "round": 2
        }
      ],
      "disposition": {
        "kind": "legacy"
      }
    },
    {
      "entry": "d15fb7d6629c8d96efd7a365939134f8df49295f57c46fd85df1c6274695746a",
      "affects": ".ai-factory/specs/trickster77777/0288-deferred-observations-are-read-as-entries-with-dispositions.md",
      "text": "The reading joins an entry by its affects and its text only, where the skills joined them by gist.\n  A remark reworded in a later review is another entry.",
      "sources": [
        {
          "step": "review",
          "round": 1
        }
      ],
      "disposition": {
        "kind": "routed",
        "target": {
          "spec": ".ai-factory/specs/trickster77777/0300-a-spec-a-routed-remark-lands-in.md"
        }
      }
    }
  ],
  "positions": []
}
"""

BETA = r"""{
  "version": 4,
  "scope": "task",
  "roadmap": "ROADMAP",
  "task": {
    "address": "1.2",
    "title": "1.2 — Beta",
    "state": "escalated"
  },
  "steps": [
    {
      "step": "plan",
      "rounds": [
        {
          "round": 1,
          "text": "# Plan: 1.2 — Beta\n\nChoose how the door locks.\n\n## Steps\n\n1. Add the lock helper.\n"
        }
      ]
    },
    {
      "step": "plan-review",
      "rounds": [
        {
          "round": 1,
          "text": "An earlier attempt of this task stopped here once.\n\n## Escalation\n\n- A leftover stop the resumed task walked past.\n\nESCALATION\n"
        }
      ]
    },
    {
      "step": "implement",
      "rounds": [
        {
          "round": 1,
          "text": "Added the lock helper behind the door type.\n\nDEVIATION: nothing — the plan held as written.\n"
        }
      ]
    },
    {
      "step": "review",
      "rounds": [
        {
          "round": 1,
          "text": "## Review\n\nThe lock helper is sound, but the licence of the helper it wraps is not\nsomething the reviewer can choose for the project.\n\n## Deferred observations\n\n- Affects: Phase 2 — The doorway's width belongs to a later phase's plan. [routed → .ai-factory/ROADMAP.md § Phase 2]\n- Affects: .ai-factory/specs/trickster77777/0285-the-skills-reach-a-runs-data-only-through-the-orchestrators-commands.md — The commands' deposit needs its writer spelled. [routed → .ai-factory/specs/trickster77777/0290-orchestrator-dispose-and-the-closure-deposit.md]\n- Affects: unknown — An old note whose marker no live vocabulary names. [audit-corroborated]\n\n## Escalation\n\n- The licence of the wrapped helper is a decision outside the reviewer's authority.\n- The decision belongs to whoever holds the project.\n\nESCALATION\n"
        }
      ]
    }
  ],
  "escalation": {
    "role": "code_reviewer",
    "step": "review",
    "round": 1,
    "text": "## Escalation\n\n- The licence of the wrapped helper is a decision outside the reviewer's authority.\n- The decision belongs to whoever holds the project.\n\nESCALATION"
  },
  "observations": [
    {
      "entry": "2ebb04be9f304b70aea0acabfd19e482ec451498344cd814bb558f0455db1086",
      "affects": "Phase 2",
      "text": "The doorway's width belongs to a later phase's plan.",
      "sources": [
        {
          "step": "review",
          "round": 1
        }
      ],
      "disposition": {
        "kind": "fixed"
      }
    },
    {
      "entry": "967fc759a94a680659026b874894b631ca8568d5d0c580fcbe14a769e4c813af",
      "affects": ".ai-factory/specs/trickster77777/0285-the-skills-reach-a-runs-data-only-through-the-orchestrators-commands.md",
      "text": "The commands' deposit needs its writer spelled.",
      "sources": [
        {
          "step": "review",
          "round": 1
        }
      ],
      "disposition": {
        "kind": "routed",
        "target": {
          "spec": ".ai-factory/specs/trickster77777/0290-orchestrator-dispose-and-the-closure-deposit.md"
        }
      }
    },
    {
      "entry": "e5403ac051e860900bb4655524fc856b4aa5b37831a1c9afd861ac344f954368",
      "affects": "unknown",
      "text": "An old note whose marker no live vocabulary names.",
      "sources": [
        {
          "step": "review",
          "round": 1
        }
      ],
      "disposition": {
        "kind": "legacy"
      }
    }
  ],
  "positions": [
    "start",
    "verify",
    "implement"
  ]
}
"""

DELTA = r"""{
  "version": 4,
  "scope": "task",
  "roadmap": "ROADMAP",
  "task": {
    "address": "1.4",
    "title": "1.4 — Delta",
    "state": "unstarted"
  },
  "steps": [],
  "escalation": null,
  "observations": [],
  "positions": []
}
"""

PHASE_ONE = r"""{
  "version": 4,
  "scope": "phase",
  "roadmap": "ROADMAP",
  "phase": 1,
  "tasks": [
    {
      "address": "1.1",
      "title": "1.1 — Alpha",
      "state": "done",
      "escalation": null,
      "observations": [
        {
          "entry": "d1d68a294e0dcd71f5634cbf2ef9006874c82ef6f471e09598ac435a0affaa9b",
          "affects": "unknown",
          "text": "The greeting module holds no word of the licence its helper wraps.",
          "sources": [
            {
              "step": "plan-review",
              "round": 2
            },
            {
              "step": "review",
              "round": 1
            }
          ],
          "disposition": {
            "kind": "dismissed"
          }
        },
        {
          "entry": "14ff5da6375ce8c769aca277560f8a6dd75ec572121edc0e2d43adc17d2e9c43",
          "affects": "Phase 2",
          "text": "The doorway's width is a later phase's own concern.",
          "sources": [
            {
              "step": "plan-review",
              "round": 2
            }
          ],
          "disposition": {
            "kind": "legacy"
          }
        },
        {
          "entry": "d15fb7d6629c8d96efd7a365939134f8df49295f57c46fd85df1c6274695746a",
          "affects": ".ai-factory/specs/trickster77777/0288-deferred-observations-are-read-as-entries-with-dispositions.md",
          "text": "The reading joins an entry by its affects and its text only, where the skills joined them by gist.\n  A remark reworded in a later review is another entry.",
          "sources": [
            {
              "step": "review",
              "round": 1
            }
          ],
          "disposition": {
            "kind": "routed",
            "target": {
              "spec": ".ai-factory/specs/trickster77777/0300-a-spec-a-routed-remark-lands-in.md"
            }
          }
        }
      ]
    },
    {
      "address": "1.1a — Refit Alpha's bell",
      "title": "1.1a — Refit Alpha's bell",
      "state": "done",
      "escalation": null,
      "observations": []
    },
    {
      "address": "1.2",
      "title": "1.2 — Beta",
      "state": "escalated",
      "escalation": {
        "role": "code_reviewer",
        "step": "review",
        "round": 1,
        "text": "## Escalation\n\n- The licence of the wrapped helper is a decision outside the reviewer's authority.\n- The decision belongs to whoever holds the project.\n\nESCALATION"
      },
      "observations": [
        {
          "entry": "2ebb04be9f304b70aea0acabfd19e482ec451498344cd814bb558f0455db1086",
          "affects": "Phase 2",
          "text": "The doorway's width belongs to a later phase's plan.",
          "sources": [
            {
              "step": "review",
              "round": 1
            }
          ],
          "disposition": {
            "kind": "fixed"
          }
        },
        {
          "entry": "967fc759a94a680659026b874894b631ca8568d5d0c580fcbe14a769e4c813af",
          "affects": ".ai-factory/specs/trickster77777/0285-the-skills-reach-a-runs-data-only-through-the-orchestrators-commands.md",
          "text": "The commands' deposit needs its writer spelled.",
          "sources": [
            {
              "step": "review",
              "round": 1
            }
          ],
          "disposition": {
            "kind": "routed",
            "target": {
              "spec": ".ai-factory/specs/trickster77777/0290-orchestrator-dispose-and-the-closure-deposit.md"
            }
          }
        },
        {
          "entry": "e5403ac051e860900bb4655524fc856b4aa5b37831a1c9afd861ac344f954368",
          "affects": "unknown",
          "text": "An old note whose marker no live vocabulary names.",
          "sources": [
            {
              "step": "review",
              "round": 1
            }
          ],
          "disposition": {
            "kind": "legacy"
          }
        }
      ]
    },
    {
      "address": "1.3",
      "title": "1.3 — Gamma",
      "state": "underway",
      "escalation": null,
      "observations": []
    },
    {
      "address": "1.4",
      "title": "1.4 — Delta",
      "state": "unstarted",
      "escalation": null,
      "observations": []
    }
  ]
}
"""

ETA = r"""{
  "version": 4,
  "scope": "task",
  "roadmap": "named",
  "task": {
    "address": "7.1",
    "title": "7.1 — Eta",
    "state": "underway"
  },
  "steps": [
    {
      "step": "plan",
      "rounds": [
        {
          "round": 1,
          "text": "# Plan: 7.1 — Eta\n\nPaint the named door.\n\n## Steps\n\n1. Paint the door.\n"
        }
      ]
    },
    {
      "step": "plan-review",
      "rounds": [
        {
          "round": 1,
          "text": "The plan names its steps.\n\n## Deferred observations\n\n- Affects: Phase 2 — the doorway's width belongs to a later phase's plan.\n\nPLAN_REVIEW_PASS\n"
        }
      ]
    },
    {
      "step": "implement",
      "rounds": [
        {
          "round": 1,
          "text": "Painted the door.\n\nDEVIATION: nothing — the plan held as written.\n"
        }
      ]
    }
  ],
  "escalation": null,
  "observations": [
    {
      "entry": "4148e4ae8a7aab4a1f4babe8074e7261c097dc11bda32c31a9e04c56eeebc23c",
      "affects": "Phase 2",
      "text": "the doorway's width belongs to a later phase's plan.",
      "sources": [
        {
          "step": "plan-review",
          "round": 1
        }
      ],
      "disposition": null
    }
  ],
  "positions": [
    "start",
    "verify",
    "implement"
  ]
}
"""

def _show(
    root: Path, *arguments: str, roadmap: str | None = "ROADMAP", cwd: Path = REPO,
) -> subprocess.CompletedProcess[bytes]:
    """Run the command as a client runs it, against the tree built under
    `root`, with the machine's base the tree carries and git's
    configuration files silenced, so the command reads no config of the
    machine it runs on. The required `--roadmap` is given as `roadmap` where
    the arguments name none; None leaves the option out."""
    if roadmap is not None and "--roadmap" not in arguments:
        arguments = ("--roadmap", roadmap, *arguments)
    environment = git_environment()
    environment["ORCHESTRATOR_CONFIG"] = str(root / "base.json")
    # A scenario task's `show` searches the runs root under the home directory.
    environment["HOME"] = str(root)
    return subprocess.run(
        [sys.executable, "-m", "orchestrator.main", "show", *arguments],
        cwd=cwd, env=environment, capture_output=True,
    )


def _project(tmp_path: Path) -> Path:
    project = build(tmp_path)
    write_surface(project, install_surface())
    return project


def _assert_shown(project: Path, expected: str, *arguments: str) -> None:
    result = _show(project.parent, *arguments)
    assert result.returncode == 0, result.stderr.decode("utf-8")
    assert result.stdout == expected.encode("utf-8")


def test_the_done_task_shows_every_step_and_its_rounds(tmp_path):
    project = _project(tmp_path)
    _assert_shown(project, ALPHA, "--project-dir", str(project), "1.1")


def test_the_escalated_task_shows_its_escalation(tmp_path):
    project = _project(tmp_path)
    _assert_shown(project, BETA, "--project-dir", str(project), "1.2")


def test_the_unstarted_task_shows_where_it_stands_and_no_steps(tmp_path):
    project = _project(tmp_path)
    _assert_shown(project, DELTA, "--project-dir", str(project), "1.4")


def test_a_phase_shows_each_task_s_standing(tmp_path):
    project = _project(tmp_path)
    _assert_shown(project, PHASE_ONE, "--project-dir", str(project), "--phase", "1")


def test_a_named_roadmap_s_task_shows_its_own_artifacts(tmp_path):
    project = _project(tmp_path)
    _assert_shown(project, ETA, "--project-dir", str(project), "--roadmap", "named", "7.1")


def test_a_scenario_task_s_escalation_names_the_scenario_s_role(tmp_path):
    """A scenario engine's record holds no step: `escalation` alone says the
    task is escalated, and names the role as the scenario spells it."""
    project = _project(tmp_path)
    factory = project / ".ai-factory"
    tasks = parse_roadmap(factory / "ROADMAP.md", keep_after_breakpoint=True).tasks
    [delta] = [task for task in tasks if task.address == "1.4"]
    stem = f"05-{delta.slug}"
    review = factory / "reviews" / f"{stem}-review-1.md"
    section = "## Escalation\n\nWhich lock does the door take?\n\nESCALATION"
    review.write_text(f"The lock is undecided.\n\n{section}\n", encoding="utf-8")
    (factory / "plans" / f"{stem}.md").write_text("# Plan: 1.4 — Delta\n", encoding="utf-8")
    (factory / "plans" / f"{stem}.json").write_text(json.dumps({
        "bases": ["0" * 40],
        "engine": "scenario",
        "rounds": {"review": [["0-cycle", "1", "0-reviewer"]]},
        "escalation": f"reviewer: Which lock does the door take? ({review})",
    }), encoding="utf-8")

    result = _show(project.parent, "--project-dir", str(project), "1.4")

    assert result.returncode == 0, result.stderr.decode("utf-8")
    shown = json.loads(result.stdout)
    assert shown["task"]["state"] == "escalated"
    assert shown["escalation"] == {"role": "reviewer", "step": "review", "round": 1, "text": section}


def test_a_leftover_escalating_artifact_is_not_the_task_s_escalation(tmp_path):
    """Pinned by the done task's bytes above: its second plan review once
    escalated, the record is closed, and `escalation` is null — the artifact
    stays a round of its step and nothing else."""
    project = _project(tmp_path)
    result = _show(project.parent, "--project-dir", str(project), "1.1")
    shown = json.loads(result.stdout)
    assert shown["task"]["state"] == "done"
    assert [round_["round"] for round_ in shown["steps"][1]["rounds"]] == [1, 2]
    assert shown["escalation"] is None
