"""Detached ordinary-CLI ownership and one retained completion delivery."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import uuid

from . import courier, surface
from .errors import SurfaceRefusal, TreeHeldRefusal, TreeLockRefusal
from .invocation import ProofWord, invocation_word, make_invocation_directory, read_proof
from .layout import _external_evidence_path
from .tree_locks import HeldLocks, hold_trees, receive_locks


def _canonical_uuid(value: str) -> str:
    try:
        if value != str(uuid.UUID(value)):
            raise ValueError("noncanonical UUID")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a canonical lowercase hyphenated UUID") from exc
    return value


def _wait(child_argv: list[str], thread_id: str | None, invocation_id: str, invocation_dir: Path,
          locks: HeldLocks) -> None:
    word = ProofWord.FAIL
    with (invocation_dir / "run.log").open("wb") as run_log:
        try:
            child = subprocess.run(
                child_argv, cwd=os.getcwd(), check=False, stdin=subprocess.DEVNULL,
                stdout=run_log, stderr=subprocess.STDOUT, pass_fds=locks.descriptors,
            )
        except OSError as exc:
            print(f"Could not start ordinary CLI child: {exc}", file=sys.stderr, flush=True)
        else:
            print(f"Ordinary CLI child return code: {child.returncode}", file=sys.stderr, flush=True)
            if child.returncode == 0:
                word = read_proof(invocation_dir / "completion.json", invocation_id)
        finally:
            # Let go as soon as the child is over: a slow send must not hold
            # the tree or the invocation. The trees go first.
            locks.close()

    print(f"Completion token: {word}", file=sys.stderr, flush=True)
    if thread_id is not None:
        # The thread's message has two tokens only.
        token = "SUCCESS" if word is ProofWord.SUCCESS else "FAIL"
        result = courier.send_codex(thread_id, token)
        if not result.sent:
            print(f"Queue delivery failed: {result.reason}", file=sys.stderr, flush=True)


def _evidence_root(evidence_root: str | None) -> Path:
    """The evidence root the caller names, or the default one."""
    return Path(evidence_root) if evidence_root is not None else (
        Path.home() / ".local/state/orchestrator/invocations"
    )


def _evidence_paths(target: str, evidence_root: str | None,
                    invocation_id: str | None) -> tuple[str, Path]:
    """The invocation id and its directory, the evidence root and the directory
    checked and neither created. The id is the caller's, or a new one where it
    gives none; a directory of that id that exists already is refused."""
    root = _external_evidence_path(Path(target), _evidence_root(evidence_root))
    if invocation_id is None:
        invocation_id = str(uuid.uuid4())
    invocation_dir = _external_evidence_path(Path(target), root / invocation_id)
    if invocation_dir.exists():
        raise FileExistsError(f"Invocation directory already exists: {invocation_dir}")
    return invocation_id, invocation_dir


def _launch(command: list[str], target: str, options: list[str], thread_id: str | None,
            invocation_id: str, invocation_dir: Path, locks: HeldLocks) -> None:
    caller_cwd = os.getcwd()
    lock_options = [text for descriptor in locks.descriptors for text in ("--lock-fd", str(descriptor))]
    child_argv = [
        sys.executable, "-P", "-m", "orchestrator.main", *command, target,
        "--completion-file", str(invocation_dir / "completion.json"),
        "--invocation-id", invocation_id, *options, *lock_options,
    ]
    with (invocation_dir / "waiter.log").open("wb") as waiter_log:
        subprocess.Popen(
            [sys.executable, "-P", "-m", "orchestrator.launcher", "_wait",
             *(["--thread", thread_id] if thread_id is not None else []),
             "--invocation-id", invocation_id, "--invocation-dir", str(invocation_dir),
             *lock_options, "--", *child_argv],
            cwd=caller_cwd, stdin=subprocess.DEVNULL, stdout=waiter_log,
            stderr=subprocess.STDOUT, start_new_session=True, close_fds=True,
            pass_fds=locks.descriptors,
        )


def cli() -> None:
    if sys.argv[1:2] == ["_wait"]:
        parser = argparse.ArgumentParser()
        parser.add_argument("--thread", type=_canonical_uuid, default=None)
        parser.add_argument("--invocation-id", required=True, type=_canonical_uuid)
        parser.add_argument("--invocation-dir", required=True, type=Path)
        parser.add_argument("--lock-fd", type=int, action="append", default=[])
        rest = sys.argv[2:]
        if "--" not in rest:
            parser.error("missing '--' before the child argv")
        split = rest.index("--")
        child_argv = rest[split + 1:]
        if not child_argv:
            parser.error("the child argv after '--' is empty")
        args = parser.parse_args(rest[:split])
        try:
            locks = receive_locks(args.lock_fd)
        except TreeLockRefusal as exc:
            parser.error(str(exc))
        _wait(child_argv, args.thread, args.invocation_id, args.invocation_dir, locks)
        return

    parser = argparse.ArgumentParser(description="Launch a detached orchestrator run")
    parser.add_argument("--thread", type=_canonical_uuid, default=None)
    parser.add_argument("--evidence-root", default=None)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("implement", "test"):
        script = commands.add_parser(name)
        script.add_argument("target")
        script.add_argument("--thread", type=_canonical_uuid, default=argparse.SUPPRESS)
        script.add_argument("--evidence-root", default=argparse.SUPPRESS)
    scenario_run = commands.add_parser("run")
    scenario_run.add_argument("scenario")
    scenario_run.add_argument("target")
    scenario_run.add_argument("--arg", action="append", default=[], metavar="NAME=VALUE")
    scenario_run.add_argument("--from-start", action="store_true")
    scenario_run.add_argument("--invocation-id", type=_canonical_uuid, default=None, metavar="UUID")
    scenario_run.add_argument("--evidence-root", default=argparse.SUPPRESS)
    status = commands.add_parser("status")
    status.add_argument("invocation_id", type=_canonical_uuid, metavar="UUID")
    status.add_argument("--evidence-root", default=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.command == "status":
        if args.thread is not None:
            parser.error("status takes no --thread")
        try:
            word = invocation_word(_evidence_root(args.evidence_root), args.invocation_id)
        except (OSError, RuntimeError) as exc:
            # `RuntimeError` is `Path.home()` finding no home.
            sys.stderr.write(f"{str(exc).splitlines()[0]}\n")
            sys.exit(1)
        print(word)
        return

    options: list[str] = []
    invocation_id: str | None = None
    if args.command == "run":
        if args.thread is not None:
            parser.error("run takes no --thread")
        command = ["run", args.scenario]
        for item in args.arg:
            options += ["--arg", item]
        if args.from_start:
            options += ["--from-start"]
        invocation_id = args.invocation_id
    else:
        if args.thread is None:
            parser.error("the following arguments are required: --thread")
        command = [args.command]
    try:
        surface.check_surface(Path(args.target).resolve())
    except SurfaceRefusal as exc:
        sys.stderr.write(f"{str(exc).splitlines()[0]}\n")
        sys.exit(1)
    locks = HeldLocks(())
    try:
        try:
            invocation_id, invocation_dir = _evidence_paths(
                args.target, args.evidence_root, invocation_id)
            if args.command == "run":
                # Taken before anything is created, so a printed pointer means
                # the trees are held.
                locks = hold_trees(Path(args.target).resolve())
            descriptor = make_invocation_directory(invocation_dir)
            # Behind the trees' locks, so the trees are let go first.
            locks = HeldLocks((*locks.descriptors, descriptor))
            _launch(command, args.target, options, args.thread, invocation_id, invocation_dir, locks)
        except TreeHeldRefusal as exc:
            sys.stderr.write(f"{str(exc).splitlines()[0]}\n")
            sys.exit(3)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, TreeLockRefusal) as exc:
            parser.error(str(exc))
        print(invocation_dir, flush=True)
    finally:
        # The waiter and the child hold copies of their own of the trees' locks
        # and the invocation's.
        locks.close()


if __name__ == "__main__":
    cli()
