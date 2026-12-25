"""Strict completion tokens, caller context, and external log isolation."""

from __future__ import annotations

import contextlib
import errno
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import uuid

import pytest

from orchestrator import courier as courier_module
from orchestrator import launcher
from orchestrator import tree_locks as tree_locks_module
from orchestrator.tree_locks import HeldLocks, hold_trees
from tests.conftest import git_in, held_tree_lock


THREAD = "11111111-1111-4111-8111-111111111111"
INVOCATION = "22222222-2222-4222-8222-222222222222"


def git_target(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True)
    return path


def invoke(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["orchestrator-launch", *args])
    launcher.cli()


@pytest.mark.parametrize("exit_code,proof,word,token", [
    (0, {"invocation_id": INVOCATION, "outcome": "SUCCESS"}, "SUCCESS", "SUCCESS"),
    (7, {"invocation_id": INVOCATION, "outcome": "SUCCESS"}, "FAIL", "FAIL"),
    (0, {"invocation_id": THREAD, "outcome": "SUCCESS"}, "FAIL", "FAIL"),
    (0, None, "FAIL", "FAIL"),
    (0, b"not JSON", "FAIL", "FAIL"),
    (0, {"invocation_id": INVOCATION, "outcome": "SUCCESS", "extra": 1}, "FAIL", "FAIL"),
    (0, {"invocation_id": INVOCATION, "outcome": "ESCALATION"}, "ESCALATION", "FAIL"),
    (7, {"invocation_id": INVOCATION, "outcome": "ESCALATION"}, "FAIL", "FAIL"),
    (0, {"invocation_id": INVOCATION, "outcome": "UNHEARD"}, "FAIL", "FAIL"),
])
def test_actual_exit_and_exact_proof_decide_single_token(monkeypatch, tmp_path, capsys, exit_code, proof, word, token):
    invocation = tmp_path / INVOCATION
    invocation.mkdir()
    proof_path = invocation / "completion.json"
    original_proof = None
    if isinstance(proof, (dict, list)):
        original_proof = json.dumps(proof).encode("utf-8")
        proof_path.write_bytes(original_proof)
    elif proof == "unreadable":
        proof_path.mkdir()
    elif proof is not None:
        original_proof = proof
        proof_path.write_bytes(original_proof)
    calls = []
    child_logs = []
    target = "./original/../target"

    def run(argv, **kwargs):
        calls.append(argv)
        assert argv == [sys.executable, "-P", "-m", "orchestrator.main", "implement", target,
                        "--completion-file", str(proof_path), "--invocation-id", INVOCATION]
        assert kwargs == dict(cwd=os.getcwd(), check=False, stdin=subprocess.DEVNULL,
                              stdout=kwargs["stdout"], stderr=subprocess.STDOUT, pass_fds=())
        assert kwargs["stdout"].name == str(invocation / "run.log")
        assert kwargs["stdout"].mode == "wb" and not kwargs["stdout"].closed
        child_logs.append(kwargs["stdout"])
        kwargs["stdout"].write(b"SUCCESS FAIL are only console text\n")
        return subprocess.CompletedProcess(argv, exit_code)

    def courier_run(argv, **kwargs):
        calls.append(argv)
        assert child_logs[0].closed
        assert (invocation / "run.log").read_bytes() == b"SUCCESS FAIL are only console text\n"
        assert argv == ["codex", "queue", "--thread", THREAD, "--message", token]
        assert kwargs == dict(timeout=30, check=True, stdin=subprocess.DEVNULL,
                              stdout=sys.stdout, stderr=subprocess.STDOUT)
        print("queue output", file=kwargs["stdout"])
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(
        run=run, DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT,
        SubprocessError=subprocess.SubprocessError,
    ))
    monkeypatch.setattr(courier_module, "subprocess", SimpleNamespace(
        run=courier_run, DEVNULL=subprocess.DEVNULL, PIPE=subprocess.PIPE,
        STDOUT=subprocess.STDOUT, SubprocessError=subprocess.SubprocessError,
        TimeoutExpired=subprocess.TimeoutExpired,
    ))
    launcher._wait([sys.executable, "-P", "-m", "orchestrator.main", "implement", target,
                    "--completion-file", str(proof_path), "--invocation-id", INVOCATION],
                   THREAD, INVOCATION, invocation, HeldLocks(()))
    assert len(calls) == 2
    captured = capsys.readouterr()
    assert captured.out == "queue output\n"
    assert f"return code: {exit_code}" in captured.err
    assert f"Completion token: {word}" in captured.err
    if original_proof is not None:
        assert proof_path.read_bytes() == original_proof
    elif proof == "unreadable":
        assert proof_path.is_dir()
    else:
        assert not proof_path.exists()
    expected_files = {"run.log", "completion.json"} if proof is not None else {"run.log"}
    assert {path.name for path in invocation.iterdir()} == expected_files


SCENARIO = "implement-roadmap"


@pytest.mark.parametrize("options,expected_options", [
    (["--arg", "roadmap=ROADMAP", "--arg", "phase=116", "--arg", "name=a b"],
     ["--arg", "roadmap=ROADMAP", "--arg", "phase=116", "--arg", "name=a b"]),
    (["--from-start", "--arg", "roadmap=ROADMAP", "--arg", "phase=116"],
     ["--arg", "roadmap=ROADMAP", "--arg", "phase=116", "--from-start"]),
])
def test_run_launches_detached_without_a_tell(monkeypatch, tmp_path, capsys, options, expected_options):
    git_target(tmp_path / "target")
    caller = tmp_path / "caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setattr(launcher.uuid, "uuid4", lambda: uuid.UUID(INVOCATION))
    invocation = tmp_path / "home/.local/state/orchestrator/invocations" / INVOCATION
    target = "../target/."
    child = [sys.executable, "-P", "-m", "orchestrator.main", "run", SCENARIO, target,
             "--completion-file", str(invocation / "completion.json"),
             "--invocation-id", INVOCATION, *expected_options]
    waiter_argvs = []
    child_argvs = []
    passed = []
    sends = []

    def popen(argv, **kwargs):
        waiter_argvs.append(argv)
        passed.append(kwargs["pass_fds"])
        return object()

    def run(argv, **kwargs):
        child_argvs.append(argv)
        kwargs["stdout"].write(b"run output\n")
        (invocation / "completion.json").write_text(json.dumps({
            "invocation_id": INVOCATION, "outcome": "SUCCESS",
        }), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(
        Popen=popen, run=run, DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT,
        SubprocessError=subprocess.SubprocessError,
    ))
    monkeypatch.setattr(courier_module, "subprocess", SimpleNamespace(
        run=lambda *a, **k: sends.append(a), DEVNULL=subprocess.DEVNULL, PIPE=subprocess.PIPE,
        STDOUT=subprocess.STDOUT, SubprocessError=subprocess.SubprocessError,
        TimeoutExpired=subprocess.TimeoutExpired,
    ))
    invoke(monkeypatch, "run", SCENARIO, target, *options)
    assert capsys.readouterr().out == str(invocation.resolve()) + "\n"
    [descriptors] = passed
    assert len(set(descriptors)) == 2
    lock_options = [text for descriptor in descriptors for text in ("--lock-fd", str(descriptor))]
    child += lock_options
    assert waiter_argvs == [[sys.executable, "-P", "-m", "orchestrator.launcher", "_wait",
                             "--invocation-id", INVOCATION, "--invocation-dir", str(invocation.resolve()),
                             *lock_options, "--", *child]]
    # The launcher's descriptors are closed in this one process, so the waiter
    # is handed no lock: those numbers must not be closed or reused.
    launcher._wait(waiter_argvs[0][waiter_argvs[0].index("--") + 1:], None, INVOCATION, invocation,
                   HeldLocks(()))
    assert child_argvs == [child]
    assert sends == []
    assert {path.name for path in invocation.iterdir()} == {"waiter.log", "run.log", "completion.json"}


def test_the_launcher_never_imports_main():
    assert not hasattr(launcher, "main")
    imported = {
        name for value in vars(launcher).values()
        for name in [value.__name__ if isinstance(value, type(sys)) else getattr(value, "__module__", "")]
        if isinstance(name, str) and name.startswith("orchestrator.") and name != "orchestrator.launcher"
    }
    assert imported <= {
        "orchestrator.courier", "orchestrator.layout", "orchestrator.surface", "orchestrator.errors",
        "orchestrator.tree_locks", "orchestrator.invocation",
    }


# ---------------------------------------------------------------------------
# The launcher's locks
# ---------------------------------------------------------------------------


def _is_held(toplevel):
    try:
        with held_tree_lock(toplevel):
            return False
    except BlockingIOError:
        return True


def _launcher_stand_in(monkeypatch, **calls):
    """Replace the launcher's `subprocess` alone, so the locks still ask git."""
    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(
        DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT,
        SubprocessError=subprocess.SubprocessError, **calls,
    ))


def test_the_waiter_of_a_run_logs_an_escalation_and_sends_nothing(monkeypatch, tmp_path, capsys):
    invocation = tmp_path / INVOCATION
    invocation.mkdir()
    sends = []

    def run(argv, **kwargs):
        (invocation / "completion.json").write_text(json.dumps({
            "invocation_id": INVOCATION, "outcome": "ESCALATION",
        }), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0)

    _launcher_stand_in(monkeypatch, run=run)
    monkeypatch.setattr(courier_module, "send_codex", lambda *args: sends.append(args))

    launcher._wait(["child"], None, INVOCATION, invocation, HeldLocks(()))

    assert "Completion token: ESCALATION" in capsys.readouterr().err
    assert sends == []


def _recording_popen(monkeypatch):
    started = []
    _launcher_stand_in(monkeypatch, Popen=lambda argv, **kwargs: started.append((argv, kwargs)))
    return started


def _launch_run(monkeypatch, target, evidence_root):
    invoke(monkeypatch, "--evidence-root", str(evidence_root), "run", SCENARIO, str(target))


def test_a_launched_run_beside_a_held_tree_exits_3_and_leaves_nothing(monkeypatch, tmp_path, capsys):
    target = git_target(tmp_path / "target")
    evidence = tmp_path / "evidence"
    started = _recording_popen(monkeypatch)

    with held_tree_lock(target):
        with pytest.raises(SystemExit) as stopped:
            _launch_run(monkeypatch, target, evidence)

    assert stopped.value.code == 3
    captured = capsys.readouterr()
    assert captured.err == f"Another run holds the tree {target.resolve()}\n"
    assert captured.out == ""
    assert not evidence.exists()
    assert started == []


def test_a_launched_run_of_a_tree_that_cannot_be_locked_exits_2(monkeypatch, tmp_path, capsys):
    target = git_target(tmp_path / "target")
    evidence = tmp_path / "evidence"
    started = _recording_popen(monkeypatch)

    def unsupported(descriptor, operation):
        raise OSError(errno.ENOTSUP, "Operation not supported")

    monkeypatch.setattr(tree_locks_module.fcntl, "flock", unsupported)

    with pytest.raises(SystemExit) as stopped:
        _launch_run(monkeypatch, target, evidence)

    assert stopped.value.code == 2
    captured = capsys.readouterr()
    assert "cannot be locked" in captured.err
    assert captured.out == ""
    assert not evidence.exists()
    assert started == []


def test_a_launched_run_hands_the_lock_of_each_tree_to_its_waiter(monkeypatch, tmp_path):
    target = git_target(tmp_path / "target")
    shared = git_target(tmp_path / "shared")
    for repository in (target, shared):
        git_in(repository, "commit", "-q", "--allow-empty", "-m", "the base")
    folder = shared / "ai-factory" / "project-a"
    folder.mkdir(parents=True)
    target.joinpath(".ai-factory").symlink_to(folder)
    started = []

    def popen(argv, **kwargs):
        started.append((argv, kwargs["pass_fds"], _is_held(target), _is_held(shared)))

    _launcher_stand_in(monkeypatch, Popen=popen)

    _launch_run(monkeypatch, target, tmp_path / "evidence")

    [(argv, pass_fds, target_held, shared_held)] = started
    assert len(set(pass_fds)) == 3
    lock_options = [text for descriptor in pass_fds for text in ("--lock-fd", str(descriptor))]
    split = argv.index("--")
    assert argv[split - len(lock_options):split] == lock_options
    assert argv[:split].count("--lock-fd") == 3
    child = argv[split + 1:]
    assert child[-len(lock_options):] == lock_options
    assert child.count("--lock-fd") == 3
    assert target_held and shared_held
    assert not _is_held(target)
    assert not _is_held(shared)


def test_a_launched_run_takes_the_callers_id(monkeypatch, tmp_path, capsys):
    target = git_target(tmp_path / "target")
    evidence = tmp_path / "evidence"
    started = _recording_popen(monkeypatch)

    invoke(monkeypatch, "run", SCENARIO, str(target), "--invocation-id", INVOCATION,
           "--evidence-root", str(evidence))

    directory = (evidence / INVOCATION).resolve()
    assert capsys.readouterr().out == str(directory) + "\n"
    [(argv, _)] = started
    split = argv.index("--")
    waiter, child = argv[:split], argv[split + 1:]
    for half in (waiter, child):
        assert half.count("--invocation-id") == 1
        assert half[half.index("--invocation-id") + 1] == INVOCATION
    assert waiter[waiter.index("--invocation-dir") + 1] == str(directory)
    assert child[child.index("--completion-file") + 1] == str(directory / "completion.json")


@pytest.mark.parametrize("held", [False, True], ids=["tree-free", "tree-held"])
def test_a_second_start_by_an_id_is_refused_and_leaves_the_first(monkeypatch, tmp_path, capsys, held):
    target = git_target(tmp_path / "target")
    evidence = tmp_path / "evidence"
    started = _recording_popen(monkeypatch)

    def start():
        invoke(monkeypatch, "run", SCENARIO, str(target), "--invocation-id", INVOCATION,
               "--evidence-root", str(evidence))

    start()
    directory = (evidence / INVOCATION).resolve()
    for name in ("waiter.log", "run.log", "completion.json"):
        (directory / name).write_bytes(f"the first start's {name}\n".encode())
    first = {path.name: path.read_bytes() for path in directory.iterdir()}
    capsys.readouterr()

    with held_tree_lock(target) if held else contextlib.nullcontext():
        with pytest.raises(SystemExit) as stopped:
            start()

    assert stopped.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert str(directory) in captured.err
    assert {path.name: path.read_bytes() for path in directory.iterdir()} == first
    assert [path.name for path in evidence.iterdir()] == [INVOCATION]
    assert len(started) == 1


def test_a_launched_implement_locks_no_tree(monkeypatch, tmp_path, capsys):
    target = git_target(tmp_path / "target")
    evidence = tmp_path / "evidence"
    started = _recording_popen(monkeypatch)

    with held_tree_lock(target):
        invoke(monkeypatch, "--thread", THREAD, "--evidence-root", str(evidence),
               "implement", str(target))

    [(argv, kwargs)] = started
    [invocation] = evidence.iterdir()
    assert capsys.readouterr().out == str(invocation.resolve()) + "\n"
    [descriptor] = kwargs["pass_fds"]
    split = argv.index("--")
    for half in (argv[:split], argv[split + 1:]):
        assert half.count("--lock-fd") == 1
        assert half[half.index("--lock-fd") + 1] == str(descriptor)


@pytest.mark.parametrize("starts", [True, False], ids=["child-exits", "child-does-not-start"])
def test_the_waiter_lets_the_tree_go_once_its_child_is_over(monkeypatch, tmp_path, starts):
    target = git_target(tmp_path / "target")
    invocation = tmp_path / INVOCATION
    invocation.mkdir()
    # The waiter closes this number itself, so the test never closes it.
    (descriptor,) = hold_trees(target).descriptors
    ran = []

    def run(argv, **kwargs):
        ran.append((kwargs["pass_fds"], _is_held(target)))
        if not starts:
            raise OSError("no such child")
        return subprocess.CompletedProcess(argv, 0)

    _launcher_stand_in(monkeypatch, run=run)

    invoke(monkeypatch, "_wait", "--invocation-id", INVOCATION, "--invocation-dir", str(invocation),
           "--lock-fd", str(descriptor), "--", "child")

    assert ran == [((descriptor,), True)]
    assert not _is_held(target)


# ---------------------------------------------------------------------------
# The invocation's directory: how it is made and let go
# ---------------------------------------------------------------------------


def _is_directory_held(directory):
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    finally:
        os.close(descriptor)
    return False


@pytest.mark.parametrize("command,options", [
    (["implement"], ["--thread", THREAD]),
    (["run", SCENARIO], []),
], ids=["implement", "run"])
def test_the_invocation_directory_is_held_when_the_waiter_starts(monkeypatch, tmp_path, command, options):
    target = git_target(tmp_path / "target")
    evidence = tmp_path / "evidence"
    seen = []

    def popen(argv, **kwargs):
        directory = Path(argv[argv.index("--invocation-dir") + 1])
        seen.append((
            argv[argv.index("--invocation-id") + 1],
            [path.name for path in evidence.iterdir()],
            _is_directory_held(directory),
            (directory / "waiter.log").is_file(),
        ))

    _launcher_stand_in(monkeypatch, Popen=popen)

    invoke(monkeypatch, *command, str(target), *options, "--evidence-root", str(evidence))

    [(invocation_id, entries, held, logged)] = seen
    assert entries == [invocation_id]
    assert held and logged
    # The stand-in kept no copy of the descriptor, so nothing holds it now.
    assert not _is_directory_held(evidence / invocation_id)


def test_a_directory_made_after_the_look_refuses_the_launch_and_stays(monkeypatch, tmp_path, capsys):
    target = git_target(tmp_path / "target")
    evidence = tmp_path / "evidence"
    directory = evidence / INVOCATION
    started = _recording_popen(monkeypatch)
    real_hold_trees = launcher.hold_trees

    def another_start_first(project_dir):
        directory.mkdir(parents=True)
        (directory / "waiter.log").write_bytes(b"the other start's account\n")
        return real_hold_trees(project_dir)

    monkeypatch.setattr(launcher, "hold_trees", another_start_first)

    with pytest.raises(SystemExit) as stopped:
        invoke(monkeypatch, "run", SCENARIO, str(target), "--invocation-id", INVOCATION,
               "--evidence-root", str(evidence))

    assert stopped.value.code == 2
    assert capsys.readouterr().out == ""
    assert started == []
    assert {path.name: path.read_bytes() for path in directory.iterdir()} == {
        "waiter.log": b"the other start's account\n",
    }
    assert [path.name for path in evidence.iterdir()] == [INVOCATION]
    assert not _is_held(target)


def test_a_launch_passes_by_what_was_left_under_another_name(monkeypatch, tmp_path):
    target = git_target(tmp_path / "target")
    evidence = tmp_path / "evidence"
    leftover = evidence / "starting-0123456789abcdef0123456789abcdef"
    leftover.mkdir(parents=True)
    (leftover / "waiter.log").write_bytes(b"left behind\n")
    started = _recording_popen(monkeypatch)

    invoke(monkeypatch, "run", SCENARIO, str(target), "--invocation-id", INVOCATION,
           "--evidence-root", str(evidence))

    assert len(started) == 1
    assert (evidence / INVOCATION / "waiter.log").is_file()
    assert {path.name: path.read_bytes() for path in leftover.iterdir()} == {"waiter.log": b"left behind\n"}


def _waiter_locks(tmp_path):
    """A held tree and a held invocation directory, with the two descriptors the
    waiter is handed. The waiter closes them itself, so a test never does."""
    target = git_target(tmp_path / "target")
    invocation = tmp_path / INVOCATION
    invocation.mkdir()
    (tree,) = hold_trees(target).descriptors
    directory = os.open(invocation, os.O_RDONLY)
    fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
    return target, invocation, tree, directory


def test_the_waiter_lets_the_trees_go_before_the_invocation(monkeypatch, tmp_path):
    target, invocation, tree, directory = _waiter_locks(tmp_path)
    _launcher_stand_in(monkeypatch, run=lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0))
    real_close = os.close
    record = []

    def close(descriptor):
        # Once only: the number is reused after it is closed.
        if descriptor == directory and not record:
            record.append((_is_held(target), _is_directory_held(invocation)))
        real_close(descriptor)

    monkeypatch.setattr(os, "close", close)

    invoke(monkeypatch, "_wait", "--invocation-id", INVOCATION, "--invocation-dir", str(invocation),
           "--lock-fd", str(tree), "--lock-fd", str(directory), "--", "child")

    assert record == [(False, True)]
    assert not _is_held(target)
    assert not _is_directory_held(invocation)


def test_the_waiter_lets_the_tree_and_the_invocation_go_before_it_sends(monkeypatch, tmp_path):
    target, invocation, tree, directory = _waiter_locks(tmp_path)
    _launcher_stand_in(monkeypatch, run=lambda argv, **kwargs: subprocess.CompletedProcess(argv, 0))
    held = []

    def send_codex(thread_id, token):
        held.append((_is_held(target), _is_directory_held(invocation)))
        return SimpleNamespace(sent=True)

    monkeypatch.setattr(courier_module, "send_codex", send_codex)

    invoke(monkeypatch, "_wait", "--thread", THREAD, "--invocation-id", INVOCATION,
           "--invocation-dir", str(invocation), "--lock-fd", str(tree), "--lock-fd", str(directory),
           "--", "child")

    assert held == [(False, False)]
