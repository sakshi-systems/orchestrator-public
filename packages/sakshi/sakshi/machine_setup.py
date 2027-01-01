"""The set-up of a person's machine: the acts that lay the adapters in Sakshi's
state directory, the held heads' Hermes profile where the person has Hermes, the
head's line and the letters' hook in the person's Claude settings and the service
that starts Sakshi, the act that starts him anew by that service, and the act
that takes away what was laid, the profile excepted, and their order.

What these acts know of the machine is a field of `Machine`, handed in: nothing
here reads the process's own environment, home, user or platform, and every
outside command goes through the one callable `run`.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from collections.abc import (
    Callable,
    Collection,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from foundation.whole_file import write_whole

from .adapter import (
    CLAUDE,
    CODEX,
    Adapter,
    adapter_folder,
    check,
    install,
    installed,
    named,
    service_path,
)
from .head_line import (
    HEAD_LINE,
    LETTERS_HOOK,
    SettingsEntry,
    SettingsRefused,
    with_line,
    without_line,
)
from .held_list import LIST_NAME, HeldList
from .hermes_profile import (
    KEYS,
    PROFILE,
    ask,
    is_home_of_heads,
    is_off,
    make,
    switch_off,
)
from .sakshi_settings import SETTINGS_NAME, load_sakshi_settings
from .service import (
    CommandRunnerProtocol,
    KeeperAct,
    ObservationFailure,
    ServiceObservation,
    ServiceProtocol,
)

RESTART_WAIT = 120
RESTART_POLL_INTERVAL = 1

# Each entry of Claude's settings under the name it is printed by, in the order
# in which the entries are laid and taken away.
_SETTINGS_ENTRIES = (("Head's line", HEAD_LINE),
                     ("Letters' hook", LETTERS_HOOK))


@dataclass(frozen=True)
class Machine:
    """The machine as the set-up knows it: the person's home, the environment
    of the call, Sakshi's state directory and his log.

    ``living`` says whether a Sakshi lives, ``runtimes`` are the names a listed
    head's runtime and a hand's may have, ``run`` takes an argument list and
    gives the exit status and the output. ``monotonic`` and ``sleep`` measure
    and schedule waits."""

    home: Path
    environment: Mapping[str, str]
    state: Path
    log: Path
    living: Callable[[], bool]
    runtimes: Collection[str]
    run: CommandRunnerProtocol
    service: ServiceProtocol
    monotonic: Callable[[], float]
    sleep: Callable[[float], None]


def run_command(
    argv: Sequence[str], *, timeout: float | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, str]:
    """Give the command's status and combined output, with an optional timeout.

    A command that cannot be started gives status 127 and the error's text.
    A command that exceeds its timeout raises subprocess.TimeoutExpired.
    """
    try:
        completed = subprocess.run(
            argv, check=False, stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout,
            env=env)
    except OSError as error:
        return 127, str(error)
    # taken as bytes, so that no output can fail the decoding
    return completed.returncode, os.fsdecode(completed.stdout)


@contextmanager
def _told(act: str, path: Path) -> Iterator[None]:
    """End by a message that names the path and the error where a read, a write
    or a removal fails."""
    try:
        yield
    except OSError as error:
        raise SystemExit(f"Cannot {act} {path}: {error}") from None


def _failed(what: str, command: str, status: int, output: str) -> str:
    """The text of a failed call of an outside command: what could not be done,
    the command's name, the status it ended with and what it said."""
    return f"{what}: {command} ended with {status}\n{output}".rstrip()


def _tell_keeper(act: KeeperAct) -> NoReturn:
    print(f"Service: root's act is owed, {act.path}")
    for command in act.commands:
        print(command)
    raise SystemExit(act.reason)


def _refuse_in_a_head(machine: Machine) -> None:
    """Refuse an act that ends the service where a held head calls it.

    There are two signs of one: a Hermes head is given no `SAKSHI_HEAD`, and
    its shell has the profile's folder as `HERMES_HOME`."""
    home = machine.environment.get("HERMES_HOME", "")
    if "SAKSHI_HEAD" in machine.environment or is_home_of_heads(home):
        raise SystemExit("This would end the head it was called in; call it "
                         "from a terminal")


def _ask_state(machine: Machine) -> None:
    """Read Sakshi's settings and his list for their refusals alone: a file that
    would refuse his start refuses the act."""
    load_sakshi_settings(machine.state / SETTINGS_NAME, machine.runtimes)
    HeldList.read(machine.state / LIST_NAME, machine.runtimes)


def _settings_file(home: Path) -> Path:
    """Where Claude's settings lie in a home, no link resolved.

    `CLAUDE_CONFIG_DIR` is not asked: the service does not carry it, so the
    heads under the service read the settings in the home."""
    return home / ".claude/settings.json"


def _changed(
    file: Path, change: Callable[[str, SettingsEntry], str],
    entry: SettingsEntry,
) -> tuple[str, str]:
    """The text that stands in Claude's settings, `{}` where there is no file,
    and what `change` makes of it for the entry. Nothing is written, and a file
    that cannot be read as settings is refused."""
    try:
        try:
            standing = file.read_bytes().decode("utf-8")
        except FileNotFoundError:
            standing = "{}"
        return standing, change(standing, entry)
    except (OSError, UnicodeDecodeError, SettingsRefused) as error:
        raise SystemExit(f"Cannot read Claude's settings {file}, which were "
                         f"left as they are: {error}") from None


def _write_settings(file: Path, text: str) -> None:
    """Write Claude's settings where their links lead, with the mode they had.

    `write_whole` lays a new file of mode 0600 over the name it is given, so a
    link at that name would be replaced and the file's mode lost."""
    with _told("write", file):
        target = file.resolve()
        try:
            mode = stat.S_IMODE(target.stat().st_mode)
        except FileNotFoundError:
            mode = None
        write_whole(target, text)
        if mode is not None:
            target.chmod(mode)


def _lay_line(file: Path, entry: SettingsEntry) -> str:
    """Lay an entry of Claude's settings, the head's line or the letters' hook,
    where it does not stand as it should, and say what was done."""
    standing, text = _changed(file, with_line, entry)
    if text == standing:
        return "stood"
    _write_settings(file, text)
    return ("laid" if without_line(standing, entry) == standing
            else "corrected")


def _lay_adapter(machine: Machine, adapter: Adapter, folder: Path) -> str:
    """Install an adapter where it does not stand as it should, and say what was
    done.

    The versions alone are not taken for a whole install: the harness that an
    adapter carries comes as an optional package, and npm writes the versions
    and calls the install a success although that harness did not come. So the
    adapter is asked too, before it is said to stand and after every install."""
    with _told("read", folder):
        stands = installed(adapter, folder)
        # Asked before npm is called, which writes the file anew.
        was_named = named(adapter, folder)
    if stands:
        status, _output = machine.run(check(adapter, folder))
        if status == 0:
            return "stood"
    print("Installing the adapter, which can take some minutes")
    status, output = machine.run(install(adapter, folder))
    if status != 0:
        raise SystemExit(_failed(
            f"Cannot install the adapter in {folder}", "npm", status, output))
    status, output = machine.run(check(adapter, folder))
    if status != 0:
        raise SystemExit(_failed(
            f"The adapter in {folder} does not answer, and the same call of "
            "sakshi setup installs it again", adapter.question[0], status,
            output))
    return "corrected" if was_named else "laid"


def _lay_profile(machine: Machine) -> str:
    """Make the held heads' Hermes profile where there is none, switch off in it
    each key that is not off, and say what was done."""
    first = machine.run(ask(KEYS[0]))
    made = first[0] != 0
    if made:
        status, output = machine.run(make())
        if status != 0:
            raise SystemExit(_failed(
                f"Cannot make Hermes's profile {PROFILE}", "hermes", status,
                output))
        # Asked anew: the copy carries the person's own value.
        first = machine.run(ask(KEYS[0]))
    done = "laid" if made else "stood"
    for key in KEYS:
        answer = first if key == KEYS[0] else machine.run(ask(key))
        if is_off(*answer):
            continue
        status, output = machine.run(switch_off(key))
        if status != 0:
            raise SystemExit(_failed(
                f"Cannot set {key} in Hermes's profile {PROFILE}", "hermes",
                status, output))
        if not made:
            done = "corrected"
    return done


def set_up(machine: Machine) -> None:
    """Lay the adapters, then the held heads' Hermes profile, then the head's
    line and the letters' hook and then the service, which starts the heads that
    need what is laid before it, and load the service where no Sakshi lives. A
    living one is never stopped by it: `start_anew` does that, where the person
    asks for it.

    Claude's adapter is laid always, Codex's where `codex` is on the caller's
    `PATH` or its folder is there already, and the profile where `hermes` is on
    that `PATH`.

    Common inputs are validated before the first act. The daemon checks its
    service at the final service step."""
    # An empty text finds nothing; None would search the process's own PATH.
    path = machine.environment.get("PATH", "")
    found = shutil.which("sakshi", path=path)
    if found is None:
        raise SystemExit("sakshi is not on the PATH; `uv tool update-shell` "
                         "puts uv's commands on it")
    # Made absolute by its text alone: resolved through its link it would name
    # a file that an update takes away.
    command = os.path.abspath(found)
    missing = [name for name in ("node", "npm")
               if shutil.which(name, path=path) is None]
    if missing:
        raise SystemExit(f"{' and '.join(missing)} "
                         f"{'is' if len(missing) == 1 else 'are'} not on the "
                         "PATH; Node 22 or newer brings node and npm")
    _ask_state(machine)
    settings = _settings_file(machine.home)
    # The reading judges the events of both entries.
    _changed(settings, with_line, HEAD_LINE)
    claude = adapter_folder(CLAUDE, machine.state)
    # Made before the first act: a PATH that the file cannot carry ends the call
    # here, with nothing laid. Claude's commands alone go in front: a head's
    # shell is to find the person's own `codex`.
    definition = machine.service.prepare(command, service_path(path, claude))

    done = _lay_adapter(machine, CLAUDE, claude)
    print(f"{CLAUDE.name}: {done}, {claude}")

    codex = adapter_folder(CODEX, machine.state)
    if shutil.which("codex", path=path) or os.path.lexists(codex):
        done = _lay_adapter(machine, CODEX, codex)
        print(f"{CODEX.name}: {done}, {codex}")
    else:
        print(f"{CODEX.name}: left alone, codex is not on the PATH")

    if shutil.which("hermes", path=path):
        done = _lay_profile(machine)
        print(f"Hermes's profile: {done}, {PROFILE}")
    else:
        print("Hermes's profile: left alone, hermes is not on the PATH")

    for name, entry in _SETTINGS_ENTRIES:
        done = _lay_line(settings, entry)
        print(f"{name}: {done}, {settings}")

    done = machine.service.lay(definition)
    if isinstance(done, KeeperAct):
        _tell_keeper(done)
    print(f"Service: {done}, {machine.service.path}")

    living = machine.living()
    owed = machine.service.start(living=living)
    if owed is not None:
        _tell_keeper(owed)
    if living:
        print("Sakshi is running and goes on as he is. To start him anew, "
              "call sakshi setup --restart in a terminal; it cuts a turn that "
              "does not end in time.")
    else:
        print(f"Sakshi is starting. His log is {machine.log}")

    entry = {"Sakshi": {"type": "custom", "command": command,
                        "args": ["window"], "env": {}}}
    print("This entry goes into Zed's settings:")
    print('"agent_servers": ' + json.dumps(entry, indent=2))
    print("A first head is held by:")
    print("sakshi hold <folder> --runtime <runtime> --model <model> "
          "--effort <effort>")


def _observe(
    machine: Machine, *, timeout: float | None = None
) -> ServiceObservation:
    result = machine.service.observe(timeout=timeout)
    if isinstance(result, ObservationFailure):
        raise SystemExit(f"Cannot observe the service: {result.diagnostic}\n"
                         f"Sakshi's log is {machine.log}")
    return result


def _restart_living(machine: Machine) -> bool:
    try:
        return machine.living()
    except SystemExit as error:
        raise SystemExit(f"{error}\nSakshi's log is {machine.log}") from None


def _wait_for_restart(machine: Machine, prior_pid: int | None) -> None:
    deadline = machine.monotonic() + RESTART_WAIT
    remaining = deadline - machine.monotonic()
    while remaining > 0:
        sample = _observe(machine, timeout=remaining)
        living = _restart_living(machine)
        remaining = deadline - machine.monotonic()
        if remaining <= 0:
            break
        if living and sample.pid is not None and sample.pid != prior_pid:
            return
        machine.sleep(min(RESTART_POLL_INTERVAL, remaining))
        remaining = deadline - machine.monotonic()
    raise SystemExit(f"Sakshi did not start anew within {RESTART_WAIT} seconds. "
                     f"His log is {machine.log}")


def start_anew(machine: Machine) -> None:
    """Restart the service and wait for a new process with the singleton lock."""
    _refuse_in_a_head(machine)
    file = machine.service.path
    if not os.path.isfile(file):
        raise SystemExit(f"There is no service at {file}; sakshi setup lays it")
    _ask_state(machine)

    observation = _observe(machine)
    living = _restart_living(machine)
    if living and observation.pid is None:
        raise SystemExit("A Sakshi is still running and was started by hand. "
                         "End him where he was started, then call "
                         "sakshi setup --restart again")
    if living:
        print("Ending the service, which can take a minute")

    def require_free_lock() -> None:
        if _restart_living(machine):
            raise SystemExit("A Sakshi is still running although the service is "
                             "gone, so none was started. If he was started by "
                             "hand, end him where he was started, then call "
                             "sakshi setup --restart again")

    outcome = machine.service.restart(
        observation.pid if living else None, require_free_lock)
    if isinstance(outcome, KeeperAct):
        _tell_keeper(outcome)
    _wait_for_restart(machine, outcome.prior_pid)
    print(f"Sakshi was started anew. His log is {machine.log}")


def take_away(machine: Machine) -> None:
    """Unload the service, which ends the Sakshi it started, and remove its
    file, then take out the head's line and the letters' hook and remove the
    adapters' folders. The service's file stays where the service may still be
    loaded.

    The line, the hook and the adapters go after his end, so that none of them
    goes from under a living head: where a Sakshi lives that the service did not
    start, they all stay.

    The held heads' Hermes profile stays, since their sessions lie in it."""
    _refuse_in_a_head(machine)
    settings = _settings_file(machine.home)
    # Read for its refusals, before the service is touched; the reading judges
    # the events of both entries.
    _changed(settings, without_line, HEAD_LINE)

    if machine.living():
        print("Ending the service, which can take a minute")
    done = machine.service.remove()
    if isinstance(done, KeeperAct):
        _tell_keeper(done)
    print(f"Service: {done}, {machine.service.path}")

    if machine.living():
        raise SystemExit("A Sakshi is still running which the service did not "
                         "start, so the head's line, the letters' hook and the "
                         "adapters stay. End him where he was started, then call "
                         "sakshi setup --remove again: it takes away the rest")
    for name, entry in _SETTINGS_ENTRIES:
        # Read again: the wait for his end can take a minute, in which Claude
        # may have written the file.
        standing, text = _changed(settings, without_line, entry)
        done = "not there"
        if text != standing:
            _write_settings(settings, text)
            done = "taken away"
        print(f"{name}: {done}, {settings}")

    for adapter in (CLAUDE, CODEX):
        folder = adapter_folder(adapter, machine.state)
        done = "not there"
        # Looked for first: a removal can also end by a file that is not there
        # where the folder is only half removed.
        if os.path.lexists(folder):
            with _told("remove", folder):
                shutil.rmtree(folder)
            done = "taken away"
        print(f"{adapter.name}: {done}, {folder}")

    # An empty text finds nothing; None would search the process's own PATH.
    if shutil.which("hermes", path=machine.environment.get("PATH", "")):
        print("Hermes's profile: left, it holds the heads' sessions")
