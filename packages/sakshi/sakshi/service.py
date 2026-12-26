"""The service port used by machine setup."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class CommandRunnerProtocol(Protocol):
    def __call__(
        self, argv: Sequence[str], *, timeout: float | None = None
    ) -> tuple[int, str]: ...


@dataclass(frozen=True)
class ServiceObservation:
    registered: bool
    pid: int | None = None


@dataclass(frozen=True)
class ObservationFailure:
    diagnostic: str


@dataclass(frozen=True)
class RestartInitiated:
    prior_pid: int | None


@dataclass(frozen=True)
class KeeperAct:
    path: Path
    commands: tuple[str, ...]
    reason: str


class ServiceProtocol(Protocol):
    @property
    def path(self) -> Path: ...

    def prepare(self, command: str, path: str) -> str: ...

    def lay(self, definition: str) -> str | KeeperAct: ...

    def observe(
        self, *, timeout: float | None = None
    ) -> ServiceObservation | ObservationFailure: ...

    def start(self, *, living: bool) -> KeeperAct | None: ...

    def restart(
        self, prior_pid: int | None, require_free_lock: Callable[[], None]
    ) -> RestartInitiated | KeeperAct: ...

    def remove(self) -> str | KeeperAct: ...
