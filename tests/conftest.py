import fcntl
import json
import os
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pytest

from foundation.git_runner import REPOSITORY_LOCATION_VARIABLES
from orchestrator import courier as courier_module
from orchestrator import surface as surface_module


# The real check, kept so a test that proves the check sets it back in its own body.
REAL_CHECK_SURFACE = surface_module.check_surface


def pytest_sessionfinish(session, exitstatus):
    # NO_TESTS_COLLECTED (5) is the success condition for the empty scaffold.
    # Once real tests exist they collect normally and this never fires.
    if exitstatus == 5:
        session.exitstatus = 0


@pytest.fixture(autouse=True)
def _no_repository_location_variables(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """No test inherits a repository-location variable: a pytest run
    started by a git hook would otherwise aim every git call, ``git_in``
    and the direct ``subprocess.run`` calls alike, at the hook's
    repository and damage it.  A test that sets one of these names
    itself does so after this fixture ran, in its own body, and keeps
    its effect."""
    for name in REPOSITORY_LOCATION_VARIABLES:
        monkeypatch.delenv(name, raising=False)


class bounded_sleep:
    """A sleep stand-in that fails the test after a fixed number of calls, so a
    wait that never ends fails instead of hanging. Every test that runs a
    HeadAgentBackend's wait gives the backend one of these."""

    def __init__(self, limit: int = 5) -> None:
        self.limit = limit
        self.calls = 0

    def __call__(self, seconds: float) -> None:
        self.calls += 1
        if self.calls > self.limit:
            raise AssertionError("the wait never found its answer")


@pytest.fixture(autouse=True)
def _exchanges_nowhere(tmp_path, monkeypatch):
    """No test touches the real exchange root: the placement is aimed at a
    directory of the test's own."""
    from orchestrator import exchange as exchange_module
    monkeypatch.setattr(exchange_module, "_ROOT", tmp_path / "test-exchanges")


@pytest.fixture(autouse=True)
def _run_records_nowhere(tmp_path, monkeypatch):
    """No test touches the real root of the runs' records: it is aimed at a
    directory of the test's own."""
    from orchestrator import run_record as run_record_module
    monkeypatch.setattr(run_record_module, "_ROOT", tmp_path / "test-runs")


@pytest.fixture(autouse=True)
def _surface_check_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """No in-process test is refused for its project's surface: the projects
    they build hold no surface file, so the check is a stand-in that returns.
    A test that proves the check sets the real function back in its own body."""
    monkeypatch.setattr(surface_module, "check_surface", lambda project_dir: None)


@pytest.fixture(autouse=True)
def _courier_sends_nowhere(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reaches a real codex or Sakshi: the courier's subprocess is a
    stand-in whose run raises, keeping the module's constants and exception
    types, and the function that runs its command to Sakshi is the same
    raising stand-in.  A test that sends without its own stand-in fails instead
    of calling the executable; a test that sets its own replaces it."""
    def _refuse(*args, **kwargs):
        raise AssertionError("a test sent without its own stand-in")

    monkeypatch.setattr(courier_module, "run_active_child", _refuse)

    monkeypatch.setattr(courier_module, "subprocess", SimpleNamespace(
        run=_refuse,
        DEVNULL=subprocess.DEVNULL,
        PIPE=subprocess.PIPE,
        STDOUT=subprocess.STDOUT,
        SubprocessError=subprocess.SubprocessError,
        TimeoutExpired=subprocess.TimeoutExpired,
        CompletedProcess=subprocess.CompletedProcess,
    ))


@pytest.fixture(autouse=True)
def _no_git_configuration_channels(
        monkeypatch: pytest.MonkeyPatch) -> None:
    """No test inherits a git configuration channel: the product's
    ``run_git`` keeps ``GIT_CONFIG``, ``GIT_CONFIG_PARAMETERS``,
    ``GIT_CONFIG_COUNT`` and the numbered key and value names in the
    environment it hands git, so a shell that carries one — a
    ``core.hooksPath`` among them — would silently reconfigure every
    git the tests run.  A test that sets a channel itself does so
    after this fixture ran, in its own body, and keeps its effect."""
    for name in ("GIT_CONFIG", "GIT_CONFIG_PARAMETERS", "GIT_CONFIG_COUNT"):
        monkeypatch.delenv(name, raising=False)
    numbered = [name for name in os.environ
                if name.startswith("GIT_CONFIG_KEY_")
                or name.startswith("GIT_CONFIG_VALUE_")]
    for name in numbered:
        monkeypatch.delenv(name, raising=False)


@dataclass(frozen=True)
class GitStand:
    """A local bare origin and its clones.

    ``origin`` holds ``main`` with ``base_commit`` and, after it,
    ``main_commit``, and ``refs/pull/1/head`` at ``head_commit``, a
    child of ``base_commit`` and not of ``main_commit``.  ``seed`` is a
    clone to build more history with, ``checkout`` a clone that has
    fetched the pull request's head and serves as a repository's
    checkout.
    """

    origin: Path
    seed: Path
    checkout: Path
    base_commit: str
    head_commit: str
    main_commit: str


def git_environment() -> dict[str, str]:
    """The host environment with git's configuration files silenced, so
    the tests read no config of the machine they run on."""
    env = dict(os.environ)
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return env


def _commit_environment() -> dict[str, str]:
    env = git_environment()
    env.update(GIT_AUTHOR_NAME="Sakshi Test",
               GIT_AUTHOR_EMAIL="test@example.invalid",
               GIT_COMMITTER_NAME="Sakshi Test",
               GIT_COMMITTER_EMAIL="test@example.invalid")
    return env


def git_in(cwd: Path, *arguments: str, input: str | None = None) -> str:
    """Run git synchronously and return its standard output; used to
    build the history the tests lay worktrees from, plumbing calls
    reading their input from the given text."""
    result = subprocess.run(["git", *arguments], cwd=str(cwd),
                            env=_commit_environment(),
                            capture_output=True, text=True, input=input)
    if result.returncode != 0:
        raise AssertionError(f"git {arguments[:2]}: {result.stderr}")
    return result.stdout


EMPTY_COPIES_REPORT = json.dumps({"duplicates": [], "statistics": {"total": {"duplicatedLines": 0}}})


def jscpd_stand_in(folder: Path, report: str | None, *, status: int = 0,
                   stderr: str = "") -> Path:
    """Make `folder` and write into it an executable named `jscpd` that records
    its call, under `files` the relative paths of every file of the directory
    it is given last, leaves `report` where one is given, and ends with `status`.
    Returns the path of the record; the caller sets `folder` first on the
    `PATH`."""
    folder.mkdir()
    record = folder / "call.json"
    script = folder / "jscpd"
    script.write_text(
        f"#!{sys.executable}\n"
        "import json\n"
        "import os\n"
        "import sys\n"
        "from pathlib import Path\n"
        f"Path({str(record)!r}).write_text(json.dumps({{\n"
        "    'arguments': sys.argv[1:], 'directory': os.getcwd(), 'listing': os.listdir(),\n"
        "    'files': sorted(path.relative_to(sys.argv[-1]).as_posix()\n"
        "                    for path in Path(sys.argv[-1]).rglob('*') if path.is_file())}))\n"
        "print('a line the real tool prints despite --silent')\n"
        f"report = {report!r}\n"
        "if report is not None:\n"
        "    output = Path(sys.argv[sys.argv.index('--output') + 1])\n"
        "    (output / 'jscpd-report.json').write_text(report, encoding='utf-8')\n"
        f"sys.stderr.write({stderr!r})\n"
        f"sys.exit({status!r})\n",
        encoding="utf-8")
    script.chmod(0o755)
    return record


@contextmanager
def held_tree_lock(toplevel: Path):
    """Hold the lock of the repository at `toplevel` as another run does, on an
    open file of the caller's own and by no code of the product's; raises
    `BlockingIOError` where the lock is already held."""
    descriptor = os.open(toplevel / ".git" / "orchestrator-run", os.O_RDONLY | os.O_CREAT, 0o666)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(descriptor)


@pytest.fixture
def git_stand(monkeypatch: pytest.MonkeyPatch,
              tmp_path: Path) -> GitStand:
    """The hermetic git environment set for the test, a bare origin with
    a pull request's head beside a main that has moved on, and clones
    of it."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    origin = tmp_path / "origin.git"
    git_in(tmp_path, "init", "--bare", "-b", "main", str(origin))
    seed = tmp_path / "seed"
    git_in(tmp_path, "clone", str(origin), str(seed))
    (seed / "file.txt").write_text("the first content\n", encoding="utf-8")
    run_sh = seed / "run.sh"
    run_sh.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    run_sh.chmod(0o755)
    sub = seed / "sub"
    sub.mkdir()
    (sub / "more.txt").write_text("more\n", encoding="utf-8")
    git_in(seed, "add", "-A")
    git_in(seed, "commit", "-m", "the base of the pull request")
    base_commit = git_in(seed, "rev-parse", "HEAD").strip()
    git_in(seed, "push", str(origin), f"{base_commit}:refs/heads/main")
    git_in(seed, "checkout", "-b", "pr")
    (seed / "file.txt").write_text("the pull request's content\n",
                                   encoding="utf-8")
    git_in(seed, "add", "-A")
    git_in(seed, "commit", "-m", "the pull request's head")
    head_commit = git_in(seed, "rev-parse", "HEAD").strip()
    git_in(seed, "push", str(origin), f"{head_commit}:refs/pull/1/head")
    git_in(seed, "checkout", "main")
    (seed / "main-only.txt").write_text("only on main\n", encoding="utf-8")
    git_in(seed, "add", "-A")
    git_in(seed, "commit", "-m", "main has moved on")
    main_commit = git_in(seed, "rev-parse", "HEAD").strip()
    git_in(seed, "push", str(origin), f"{main_commit}:refs/heads/main")
    checkout = tmp_path / "checkout"
    git_in(tmp_path, "clone", str(origin), str(checkout))
    git_in(checkout, "fetch", "--no-tags", "--quiet", "origin",
           "refs/pull/1/head")
    return GitStand(origin=origin, seed=seed, checkout=checkout,
                    base_commit=base_commit, head_commit=head_commit,
                    main_commit=main_commit)
