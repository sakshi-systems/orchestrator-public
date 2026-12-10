"""Strict completion tokens, caller context, and external log isolation."""

from __future__ import annotations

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
from orchestrator import surface as surface_module
from orchestrator.errors import SurfaceRefusal
from tests.conftest import REAL_CHECK_SURFACE


THREAD = "11111111-1111-4111-8111-111111111111"
INVOCATION = "22222222-2222-4222-8222-222222222222"


def git_target(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True)
    return path


def invoke(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["orchestrator-launch", *args])
    launcher.cli()


@pytest.mark.parametrize("mode,evidence_root", [("implement", "../evidence"), ("test", None)])
def test_launch_and_worker_preserve_caller_context(monkeypatch, tmp_path, capsys, mode, evidence_root):
    git_target(tmp_path / "target")
    caller = tmp_path / "caller"
    caller.mkdir()
    monkeypatch.chdir(caller)
    config = caller / "claude-config.json"
    config.write_text(json.dumps({"telegram_chat_id": "chat"}), encoding="utf-8")
    monkeypatch.setenv("ORCHESTRATOR_CONFIG", str(config))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "offline-auth-marker")
    person_settings = tmp_path / "target" / ".ai-factory" / "run-settings" / "alice.json"
    person_settings.parent.mkdir(parents=True)
    person_settings.write_text(json.dumps({"runtime": "claude"}), encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setattr(launcher.uuid, "uuid4", lambda: uuid.UUID(INVOCATION))
    original_environment = dict(os.environ)
    root = tmp_path / "evidence" if evidence_root else tmp_path / "home/.local/state/orchestrator/invocations"
    invocation = root / INVOCATION
    target = "../target/."
    calls = []
    returned = []
    run_logs = []
    waiter_argvs = []

    def check_context():
        assert os.getcwd() == str(caller)
        assert dict(os.environ) == original_environment
        assert json.loads(Path(os.environ["ORCHESTRATOR_CONFIG"]).read_text()) == {"telegram_chat_id": "chat"}
        assert json.loads(person_settings.read_text()) == {"runtime": "claude"}
        assert os.environ["ANTHROPIC_API_KEY"] == "offline-auth-marker"

    def popen(argv, **kwargs):
        check_context()
        calls.append("waiter")
        assert argv == [sys.executable, "-m", "orchestrator.launcher", "_wait",
                        "--thread", THREAD, "--invocation-id", INVOCATION,
                        "--invocation-dir", str(invocation), "--",
                        sys.executable, "-m", "orchestrator.main", mode, target,
                        "--completion-file", str(invocation / "completion.json"),
                        "--invocation-id", INVOCATION]
        waiter_argvs.append(argv)
        assert kwargs == dict(cwd=str(caller), stdin=subprocess.DEVNULL,
                              stdout=kwargs["stdout"], stderr=subprocess.STDOUT,
                              start_new_session=True, close_fds=True)
        assert kwargs["stdout"].name == str(invocation / "waiter.log")
        assert kwargs["stdout"].mode == "wb" and not kwargs["stdout"].closed
        run_logs.append(kwargs["stdout"])
        return object()  # The caller neither inspects a PID nor waits for readiness.

    def run(argv, **kwargs):
        check_context()
        calls.append("child")
        assert argv == [sys.executable, "-m", "orchestrator.main", mode, target,
                        "--completion-file", str(invocation / "completion.json"),
                        "--invocation-id", INVOCATION]
        assert kwargs == dict(cwd=str(caller), check=False, stdin=subprocess.DEVNULL,
                              stdout=kwargs["stdout"], stderr=subprocess.STDOUT)
        kwargs["stdout"].write(b"configured Claude child output\n")
        (invocation / "completion.json").write_text(json.dumps({
            "invocation_id": INVOCATION, "outcome": "SUCCESS",
        }), encoding="utf-8")
        return subprocess.CompletedProcess(argv, 0)

    def courier_run(argv, **kwargs):
        check_context()
        calls.append("send")
        assert argv == ["codex", "queue", "--thread", THREAD, "--message", "SUCCESS"]
        assert kwargs == dict(timeout=30, check=True, stdin=subprocess.DEVNULL,
                              stdout=sys.stdout, stderr=subprocess.STDOUT)
        return subprocess.CompletedProcess(argv, 0)

    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(
        Popen=popen, run=run, DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT,
        SubprocessError=subprocess.SubprocessError,
    ))
    monkeypatch.setattr(courier_module, "subprocess", SimpleNamespace(
        run=courier_run, DEVNULL=subprocess.DEVNULL, PIPE=subprocess.PIPE,
        STDOUT=subprocess.STDOUT, SubprocessError=subprocess.SubprocessError,
        TimeoutExpired=subprocess.TimeoutExpired,
    ))
    real_launch = launcher._launch

    def launch(*args):
        result = real_launch(*args)
        assert isinstance(result, Path)
        returned.append(result)
        return result

    monkeypatch.setattr(launcher, "_launch", launch)
    extra = ["--evidence-root", evidence_root] if evidence_root else []
    invoke(monkeypatch, mode, target, "--thread", THREAD, *extra)
    assert returned == [invocation.resolve()]
    assert capsys.readouterr().out == str(invocation.resolve()) + "\n"
    assert calls == ["waiter"]
    assert run_logs[0].closed
    assert (invocation / "waiter.log").read_bytes() == b""

    tail = waiter_argvs[0][waiter_argvs[0].index("--") + 1:]
    launcher._wait(tail, THREAD, INVOCATION, returned[0])
    assert calls == ["waiter", "child", "send"]
    assert (invocation / "run.log").read_bytes() == b"configured Claude child output\n"
    assert {path.name for path in invocation.iterdir()} == {"waiter.log", "run.log", "completion.json"}


@pytest.mark.parametrize("location", ["root", "subdir", "symlink", "invocation-symlink"])
def test_rejects_evidence_inside_resolved_git_worktree(monkeypatch, tmp_path, capsys, location):
    target = git_target(tmp_path / "target")
    subdir = target / "subdir"
    subdir.mkdir()
    root = target
    if location == "subdir":
        root = subdir / "evidence"
    elif location == "symlink":
        root = tmp_path / "alias"
        root.symlink_to(subdir, target_is_directory=True)
    elif location == "invocation-symlink":
        root = tmp_path / "external"
        root.mkdir()
        (root / INVOCATION).symlink_to(subdir, target_is_directory=True)
        monkeypatch.setattr(launcher.uuid, "uuid4", lambda: uuid.UUID(INVOCATION))
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, "implement", str(subdir), "--thread", THREAD, "--evidence-root", str(root))
    assert exc.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "outside target Git worktree" in captured.err


@pytest.mark.parametrize("exit_code,proof,expected", [
    (0, {"invocation_id": INVOCATION, "outcome": "SUCCESS"}, "SUCCESS"),
    (0, {"invocation_id": INVOCATION, "outcome": "FAIL"}, "FAIL"),
    (7, {"invocation_id": INVOCATION, "outcome": "SUCCESS"}, "FAIL"),
    (-15, {"invocation_id": INVOCATION, "outcome": "SUCCESS"}, "FAIL"),
    (0, {"invocation_id": THREAD, "outcome": "SUCCESS"}, "FAIL"),
    (0, None, "FAIL"),
    (0, "unreadable", "FAIL"),
    (0, b"not JSON", "FAIL"),
    (0, b"\xff", "FAIL"),
    (0, [], "FAIL"),
    (0, {"invocation_id": INVOCATION}, "FAIL"),
    (0, {"invocation_id": INVOCATION, "outcome": "SUCCESS", "extra": 1}, "FAIL"),
    (0, {"invocation_id": INVOCATION, "outcome": True}, "FAIL"),
    (0, {"invocation_id": INVOCATION, "outcome": "success"}, "FAIL"),
])
def test_actual_exit_and_exact_proof_decide_single_token(monkeypatch, tmp_path, capsys, exit_code, proof, expected):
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
        assert argv == [sys.executable, "-m", "orchestrator.main", "implement", target,
                        "--completion-file", str(proof_path), "--invocation-id", INVOCATION]
        assert kwargs == dict(cwd=os.getcwd(), check=False, stdin=subprocess.DEVNULL,
                              stdout=kwargs["stdout"], stderr=subprocess.STDOUT)
        assert kwargs["stdout"].name == str(invocation / "run.log")
        assert kwargs["stdout"].mode == "wb" and not kwargs["stdout"].closed
        child_logs.append(kwargs["stdout"])
        kwargs["stdout"].write(b"SUCCESS FAIL are only console text\n")
        return subprocess.CompletedProcess(argv, exit_code)

    def courier_run(argv, **kwargs):
        calls.append(argv)
        assert child_logs[0].closed
        assert (invocation / "run.log").read_bytes() == b"SUCCESS FAIL are only console text\n"
        assert argv == ["codex", "queue", "--thread", THREAD, "--message", expected]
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
    launcher._wait([sys.executable, "-m", "orchestrator.main", "implement", target,
                    "--completion-file", str(proof_path), "--invocation-id", INVOCATION],
                   THREAD, INVOCATION, invocation)
    assert len(calls) == 2
    captured = capsys.readouterr()
    assert captured.out == "queue output\n"
    assert f"return code: {exit_code}" in captured.err
    assert f"Completion token: {expected}" in captured.err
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
    (["--roadmap", "ROADMAP.md", "--arg", "phase=116", "--arg", "name=a b"],
     ["--roadmap", "ROADMAP.md", "--arg", "phase=116", "--arg", "name=a b"]),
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
    child = [sys.executable, "-m", "orchestrator.main", "run", SCENARIO, target,
             "--completion-file", str(invocation / "completion.json"),
             "--invocation-id", INVOCATION, *expected_options]
    waiter_argvs = []
    child_argvs = []
    sends = []

    def popen(argv, **kwargs):
        waiter_argvs.append(argv)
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
    assert waiter_argvs == [[sys.executable, "-m", "orchestrator.launcher", "_wait",
                             "--invocation-id", INVOCATION, "--invocation-dir", str(invocation.resolve()),
                             "--", *child]]
    launcher._wait(waiter_argvs[0][waiter_argvs[0].index("--") + 1:], None, INVOCATION, invocation)
    assert child_argvs == [child]
    assert sends == []
    assert {path.name for path in invocation.iterdir()} == {"waiter.log", "run.log", "completion.json"}


def test_wait_dispatch_passes_the_tail_untouched(monkeypatch, tmp_path):
    received = []
    monkeypatch.setattr(launcher, "_wait", lambda *args: received.append(args))
    child = ["prog", "--flag", "--", "x y"]
    invoke(monkeypatch, "_wait", "--invocation-id", INVOCATION,
           "--invocation-dir", str(tmp_path), "--", *child)
    assert received == [(child, None, INVOCATION, tmp_path)]


@pytest.mark.parametrize("front,back,evidence", [
    (["--thread", THREAD], [], None),
    (["--evidence-root", "EVIDENCE"], ["--thread", THREAD], "EVIDENCE"),
])
def test_script_modes_keep_flags_before_or_after_the_mode(monkeypatch, tmp_path, capsys, front, back, evidence):
    target = git_target(tmp_path / "target")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setattr(launcher.uuid, "uuid4", lambda: uuid.UUID(INVOCATION))
    front = [str(tmp_path / "evidence") if a == "EVIDENCE" else a for a in front]
    waiter_argvs = []
    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(
        Popen=lambda argv, **kwargs: waiter_argvs.append(argv), DEVNULL=subprocess.DEVNULL,
        STDOUT=subprocess.STDOUT, SubprocessError=subprocess.SubprocessError,
    ))
    mode = "implement" if not evidence else "test"
    invoke(monkeypatch, *front, mode, str(target), *back)
    invocation = Path(capsys.readouterr().out.strip())
    assert waiter_argvs == [[sys.executable, "-m", "orchestrator.launcher", "_wait",
                             "--thread", THREAD, "--invocation-id", INVOCATION,
                             "--invocation-dir", str(invocation), "--",
                             sys.executable, "-m", "orchestrator.main", mode, str(target),
                             "--completion-file", str(invocation / "completion.json"),
                             "--invocation-id", INVOCATION]]


def test_run_launch_without_roadmap_is_refused(monkeypatch, tmp_path, capsys):
    popen_calls = []
    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(
        Popen=lambda *a, **k: popen_calls.append(a), DEVNULL=subprocess.DEVNULL,
        STDOUT=subprocess.STDOUT, SubprocessError=subprocess.SubprocessError,
    ))
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    monkeypatch.setenv("COLUMNS", "80")
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, "run", SCENARIO, "T")
    out, err = capsys.readouterr()
    assert exc.value.code == 2
    assert out == ""
    assert "--roadmap" in err.splitlines()[0]
    assert "the following arguments are required: --roadmap" in err
    assert popen_calls == []
    assert not (tmp_path / "home/.local/state/orchestrator/invocations").exists()


@pytest.mark.parametrize("args", [
    ["implement", "T", "--roadmap", "ROADMAP.md", "--thread", THREAD],
    ["test", "T", "--roadmap", "ROADMAP.md", "--thread", THREAD],
    ["implement", "T", "--arg", "n=v", "--thread", THREAD],
    ["test", "T", "--arg", "n=v", "--thread", THREAD],
    ["implement", "T"],
    ["--thread", THREAD, "run", "S", "T", "--roadmap", "ROADMAP.md"],
    ["run", "S", "T", "--roadmap", "ROADMAP.md", "--thread", THREAD],
])
def test_launcher_refuses_misplaced_options(monkeypatch, tmp_path, capsys, args):
    popen_calls = []
    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(
        Popen=lambda *a, **k: popen_calls.append(a), DEVNULL=subprocess.DEVNULL,
        STDOUT=subprocess.STDOUT, SubprocessError=subprocess.SubprocessError,
    ))
    with pytest.raises(SystemExit) as exc:
        invoke(monkeypatch, *args)
    assert exc.value.code == 2
    assert capsys.readouterr().out == ""
    assert popen_calls == []


@pytest.mark.parametrize("launch", [
    ["implement", "--thread", THREAD],
    ["test", "--thread", THREAD],
    ["run", "implement", "--roadmap", "ROADMAP.md"],
], ids=["implement", "test", "run"])
def test_a_project_not_at_the_install_s_surface_is_refused_before_anything_is_created(
        monkeypatch, tmp_path, capsys, launch):
    monkeypatch.setattr(surface_module, "check_surface", REAL_CHECK_SURFACE)
    target = git_target(tmp_path / "target")
    (target / ".ai-factory").mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    evidence = tmp_path / "evidence"
    popen_calls = []
    monkeypatch.setattr(launcher, "subprocess", SimpleNamespace(
        Popen=lambda *a, **k: popen_calls.append((a, k)),
        DEVNULL=subprocess.DEVNULL, STDOUT=subprocess.STDOUT,
        SubprocessError=subprocess.SubprocessError,
    ))
    with pytest.raises(SurfaceRefusal) as expected:
        REAL_CHECK_SURFACE(target.resolve())
    command, rest = launch[0], launch[1:]
    if command == "run":
        argv = [command, rest[0], str(target), *rest[1:], "--evidence-root", str(evidence)]
    else:
        argv = [command, str(target), *rest, "--evidence-root", str(evidence)]

    with pytest.raises(SystemExit) as caught:
        invoke(monkeypatch, *argv)

    captured = capsys.readouterr()
    assert caught.value.code == 1
    assert captured.out == ""
    assert captured.err.splitlines() == [str(expected.value)]
    assert not evidence.exists()
    assert not (tmp_path / "home").exists()
    assert popen_calls == []


def test_the_launcher_never_imports_main():
    assert not hasattr(launcher, "main")
    imported = {
        name for value in vars(launcher).values()
        for name in [value.__name__ if isinstance(value, type(sys)) else getattr(value, "__module__", "")]
        if isinstance(name, str) and name.startswith("orchestrator.") and name != "orchestrator.launcher"
    }
    assert imported <= {
        "orchestrator.courier", "orchestrator.layout", "orchestrator.surface", "orchestrator.errors",
    }
