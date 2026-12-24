"""Detached ordinary-CLI ownership and one retained completion delivery."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

from . import courier, surface
from .errors import SurfaceRefusal
from .layout import _external_evidence_path


def _canonical_uuid(value: str) -> str:
    try:
        if value != str(uuid.UUID(value)):
            raise ValueError("noncanonical UUID")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a canonical lowercase hyphenated UUID") from exc
    return value


def _read_proof(path: Path, invocation_id: str) -> bool:
    try:
        return json.loads(path.read_text(encoding="utf-8")) == {
            "invocation_id": invocation_id, "outcome": "SUCCESS",
        }
    except (OSError, ValueError):
        return False


def _wait(child_argv: list[str], thread_id: str | None, invocation_id: str, invocation_dir: Path) -> None:
    token = "FAIL"
    with (invocation_dir / "run.log").open("wb") as run_log:
        try:
            child = subprocess.run(
                child_argv, cwd=os.getcwd(), check=False, stdin=subprocess.DEVNULL,
                stdout=run_log, stderr=subprocess.STDOUT,
            )
        except OSError as exc:
            print(f"Could not start ordinary CLI child: {exc}", file=sys.stderr, flush=True)
        else:
            print(f"Ordinary CLI child return code: {child.returncode}", file=sys.stderr, flush=True)
            if child.returncode == 0 and _read_proof(invocation_dir / "completion.json", invocation_id):
                token = "SUCCESS"

    print(f"Completion token: {token}", file=sys.stderr, flush=True)
    if thread_id is not None:
        result = courier.send_codex(thread_id, token)
        if not result.sent:
            print(f"Queue delivery failed: {result.reason}", file=sys.stderr, flush=True)


def _launch(command: list[str], target: str, options: list[str],
            thread_id: str | None, evidence_root: str | None) -> Path:
    caller_cwd = os.getcwd()
    root = Path(evidence_root) if evidence_root is not None else (
        Path.home() / ".local/state/orchestrator/invocations"
    )
    root = _external_evidence_path(Path(target), root)
    invocation_id = str(uuid.uuid4())
    invocation_dir = _external_evidence_path(Path(target), root / invocation_id)
    root.mkdir(parents=True, exist_ok=True)
    invocation_dir.mkdir()
    child_argv = [
        sys.executable, "-P", "-m", "orchestrator.main", *command, target,
        "--completion-file", str(invocation_dir / "completion.json"),
        "--invocation-id", invocation_id, *options,
    ]
    with (invocation_dir / "waiter.log").open("wb") as waiter_log:
        subprocess.Popen(
            [sys.executable, "-P", "-m", "orchestrator.launcher", "_wait",
             *(["--thread", thread_id] if thread_id is not None else []),
             "--invocation-id", invocation_id, "--invocation-dir", str(invocation_dir),
             "--", *child_argv],
            cwd=caller_cwd, stdin=subprocess.DEVNULL, stdout=waiter_log,
            stderr=subprocess.STDOUT, start_new_session=True, close_fds=True,
        )
    return invocation_dir


def cli() -> None:
    if sys.argv[1:2] == ["_wait"]:
        parser = argparse.ArgumentParser()
        parser.add_argument("--thread", type=_canonical_uuid, default=None)
        parser.add_argument("--invocation-id", required=True, type=_canonical_uuid)
        parser.add_argument("--invocation-dir", required=True, type=Path)
        rest = sys.argv[2:]
        if "--" not in rest:
            parser.error("missing '--' before the child argv")
        split = rest.index("--")
        child_argv = rest[split + 1:]
        if not child_argv:
            parser.error("the child argv after '--' is empty")
        args = parser.parse_args(rest[:split])
        _wait(child_argv, args.thread, args.invocation_id, args.invocation_dir)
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
    scenario_run.add_argument("--evidence-root", default=argparse.SUPPRESS)
    args = parser.parse_args()

    options: list[str] = []
    if args.command == "run":
        if args.thread is not None:
            parser.error("run takes no --thread")
        command = ["run", args.scenario]
        for item in args.arg:
            options += ["--arg", item]
        if args.from_start:
            options += ["--from-start"]
    else:
        if args.thread is None:
            parser.error("the following arguments are required: --thread")
        command = [args.command]
    try:
        surface.check_surface(Path(args.target).resolve())
    except SurfaceRefusal as exc:
        sys.stderr.write(f"{str(exc).splitlines()[0]}\n")
        sys.exit(1)
    try:
        invocation_dir = _launch(command, args.target, options, args.thread, args.evidence_root)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.error(str(exc))
    print(invocation_dir, flush=True)


if __name__ == "__main__":
    cli()
