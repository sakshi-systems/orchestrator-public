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


THREAD = "11111111-1111-4111-8111-111111111111"
INVOCATION = "22222222-2222-4222-8222-222222222222"


def git_target(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True, capture_output=True)
    return path


def invoke(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["orchestrator-launch", *args])
    launcher.cli()


@pytest.mark.parametrize("exit_code,proof,expected", [
    (0, {"invocation_id": INVOCATION, "outcome": "SUCCESS"}, "SUCCESS"),
    (7, {"invocation_id": INVOCATION, "outcome": "SUCCESS"}, "FAIL"),
    (0, {"invocation_id": THREAD, "outcome": "SUCCESS"}, "FAIL"),
    (0, None, "FAIL"),
    (0, b"not JSON", "FAIL"),
    (0, {"invocation_id": INVOCATION, "outcome": "SUCCESS", "extra": 1}, "FAIL"),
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
        assert argv == [sys.executable, "-P", "-m", "orchestrator.main", "implement", target,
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
    launcher._wait([sys.executable, "-P", "-m", "orchestrator.main", "implement", target,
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
    assert waiter_argvs == [[sys.executable, "-P", "-m", "orchestrator.launcher", "_wait",
                             "--invocation-id", INVOCATION, "--invocation-dir", str(invocation.resolve()),
                             "--", *child]]
    launcher._wait(waiter_argvs[0][waiter_argvs[0].index("--") + 1:], None, INVOCATION, invocation)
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
    }
