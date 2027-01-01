"""The adapters, the head's line, the letters' hook and the service that starts
Sakshi are laid, corrected and taken away, and the service is loaded and started
anew, on a stand-in for the machine: its home with Claude's settings, its state
directory and its folder of commands lie under the test's own directory, and
`npm`, the adapters, `hermes` and `launchctl` are played by a function. No test
reaches the real ones."""

import json
import os
import plistlib
import stat
import sys
from pathlib import Path

import pytest

from sakshi.adapter import (
    CLAUDE,
    CODEX,
    Adapter,
    check,
    install,
    service_path,
)
from sakshi.hermes_profile import KEYS, ask, make, switch_off
from sakshi.login_service import (
    LoginService,
    bootout,
    bootstrap,
    service_file,
    service_text,
)
from sakshi.machine_setup import (
    Machine,
    run_command,
    set_up,
    start_anew,
    take_away,
)

USER = 501
TARGET = "gui/501/sakshi-systems.sakshi"
OBSERVE = ["launchctl", "print", TARGET]
SLEEP = "sleep"
ENDING = "Ending the service, which can take a minute"
INSTALLING = "Installing the adapter, which can take some minutes"
LEFT_ALONE = "Codex's adapter: left alone, codex is not on the PATH"
HERMES_LEFT_ALONE = "Hermes's profile: left alone, hermes is not on the PATH"
PROFILE_LEFT = "Hermes's profile: left, it holds the heads' sessions"

GROUP = {"hooks": [{
    "type": "command",
    "command": '[ -n "$SAKSHI_HEAD" ] && sakshi hook session-start || true'}]}

LETTERS_GROUP = {"matcher": "SendMessage", "hooks": [{
    "type": "command",
    "command": "command -v sakshi >/dev/null || exit 0; sakshi hook letter",
    "timeout": 150}]}

# settings in which both entries stand, with no space and no newline at the end
STANDING = (r'{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":'
            r'"[ -n \"$SAKSHI_HEAD\" ] && sakshi hook session-start || true"}'
            r']}],"PreToolUse":[{"matcher":"SendMessage","hooks":[{"type":'
            r'"command","command":"command -v sakshi >/dev/null || exit 0; '
            r'sakshi hook letter","timeout":150}]}]},"model":"opus"}')

# settings that cannot be read as such
BAD_BYTES = pytest.mark.parametrize(
    "bad", [b"{", b'{"model": "\xff"}', b'{"hooks": {"PreToolUse": {}}}'],
    ids=["no JSON", "no UTF-8", "PreToolUse no list"])


class StandIn:
    """A machine under one directory. `events` holds every argument list `run`
    was given and a mark for every sleep, in their order."""

    def __init__(self, root: Path) -> None:
        self.home = root / "home"
        self.home.mkdir()
        self.state = root / "state"
        self.state.mkdir(mode=0o700)
        self.log = self.state / "sakshi.log"
        installed = root / "installed"
        installed.mkdir()
        program = installed / "sakshi"
        program.write_text("#!/bin/sh\n", encoding="utf-8")
        program.chmod(0o755)
        self.commands = root / "commands"
        self.commands.mkdir()
        self.command = self.commands / "sakshi"
        self.command.symlink_to(program)
        for name in ("node", "npm"):
            (self.commands / name).write_text("#!/bin/sh\n", encoding="utf-8")
            (self.commands / name).chmod(0o755)
        self.environment = {"PATH": str(self.commands)}
        # a Sakshi the service started, and one started by hand
        self.living = False
        self.by_hand = False
        self.loaded = False
        self.pid: int | None = None
        self.now = 0.0
        self.observation_timeouts: list[float | None] = []
        # Timed observations sample registration, PID, lock and command cost.
        self.samples: list[tuple[bool, int | None, bool, float]] | None = None
        self.initial_observation_error: tuple[int, str] | None = None
        self.lock_answers: list[bool | SystemExit] = []
        self.lock_after_unload = False
        self.events: list[object] = []
        # the answers of `bootout` laid one by one, given before the played ones
        self.bootout_answers: list[tuple[int, str]] = []
        # the failing answer of `bootstrap`, where a test lays one
        self.bootstrap_answer: tuple[int, str] | None = None
        # the failing answer of `npm`, where a test lays one
        self.npm_answer: tuple[int, str] | None = None
        # whether npm brings the harness an adapter carries, and whether that
        # harness is there, for each of the two
        self.npm_brings_claude = True
        self.claude = False
        self.npm_brings_codex = True
        self.codex = False
        # the values of the held heads' Hermes profile, None where there is
        # none, and the person's own values, which a new one takes
        self.profile: dict[str, str] | None = None
        self.own_values = dict.fromkeys(KEYS, "true")
        # the failing answers of `hermes` a test lays, each by its call
        self.hermes_answers: dict[tuple[str, ...], tuple[int, str]] = {}
        self.adapter = self.state / "adapter"
        self.codex_adapter = self.state / "codex-adapter"
        self.file = service_file(self.home)
        self.settings = self.home / ".claude/settings.json"

    def lay_settings(self, data: bytes) -> None:
        self.settings.parent.mkdir(exist_ok=True)
        self.settings.write_bytes(data)

    def lay_codex_command(self) -> None:
        """Put a `codex` of the person's own on the `PATH`."""
        self._lay_command("codex")

    def lay_hermes_command(self) -> None:
        """Put a `hermes` of the person's own on the `PATH`."""
        self._lay_command("hermes")

    def _lay_command(self, name: str) -> None:
        program = self.commands / name
        program.write_text("#!/bin/sh\n", encoding="utf-8")
        program.chmod(0o755)

    def lay_adapter(self, adapter: Adapter, *versions: str) -> None:
        """What npm leaves in an adapter's folder, its packages at the versions
        given, in their order."""
        folder = self.state / adapter.folder
        (folder / "node_modules/.bin").mkdir(parents=True, exist_ok=True)
        names = [name for name, _ in adapter.packages]
        (folder / "package.json").write_text(
            json.dumps({"dependencies": dict(
                zip(names, versions, strict=True))}), encoding="utf-8")

    def machine(self) -> Machine:
        return Machine(
            home=self.home, environment=self.environment,
            state=self.state, log=self.log,
            living=self.probe_lock,
            runtimes=("claude",),
            run=self.run,
            service=LoginService(self.home, USER, self.log, self.run, self.sleep),
            monotonic=lambda: self.now, sleep=self.sleep)

    def probe_lock(self) -> bool:
        if self.lock_answers:
            answer = self.lock_answers.pop(0)
            if isinstance(answer, SystemExit):
                raise answer
            return answer
        return self.living or self.by_hand

    def sleep(self, seconds: float) -> None:
        self.events.append(SLEEP)
        self.now += seconds
        if self.events.count(SLEEP) > 125:
            raise AssertionError("the wait never ended")

    def run(self, argv, *, timeout=None) -> tuple[int, str]:
        argv = list(argv)
        self.events.append(argv)
        if argv == install(CLAUDE, self.adapter):
            if self.npm_answer is not None:
                return self.npm_answer
            self._installed_by(CLAUDE, argv)
            self.claude = self.npm_brings_claude
            return 0, ""
        if argv == check(CLAUDE, self.adapter):
            if self.claude:
                return 0, "1.2.3 (Claude Code)"
            return 1, "the Claude of this platform is missing"
        if argv == install(CODEX, self.codex_adapter):
            if self.npm_answer is not None:
                return self.npm_answer
            self._installed_by(CODEX, argv)
            self.codex = self.npm_brings_codex
            return 0, ""
        if argv == check(CODEX, self.codex_adapter):
            if self.codex:
                return 0, "codex-cli 1.2.3"
            return 1, "the Codex of this platform is missing"
        if argv == OBSERVE:
            self.observation_timeouts.append(timeout)
            if timeout is None and self.initial_observation_error is not None:
                return self.initial_observation_error
            if timeout is not None:
                if self.samples is not None:
                    self.loaded, self.pid, self.living, cost = self.samples.pop(0)
                    self.now += cost
                else:
                    self.pid, self.living = 200, True
            if not self.loaded:
                return 113, (
                    'Could not find service "sakshi-systems.sakshi" '
                    'in domain for user gui: 501')
            state = ("state = waiting" if self.pid is None else
                     f"state = running\n\tpid = {self.pid}")
            return 0, f"{TARGET} = {{\n\t{state}\n}}"
        if argv == bootout(USER):
            if self.bootout_answers:
                return self.bootout_answers.pop(0)
            if not self.loaded:
                return 3, "Boot-out failed: 3: No such process"
            self.loaded = False
            self.pid = None
            self.living = self.lock_after_unload
            return 0, ""
        if argv == bootstrap(USER, self.file):
            if self.bootstrap_answer is not None:
                return self.bootstrap_answer
            if self.loaded:
                return 5, "Bootstrap failed: 5: Input/output error"
            self.loaded = True
            return 0, ""
        if argv[0] == "hermes":
            return self._hermes(argv)
        raise AssertionError(f"an unknown command: {argv}")

    def _hermes(self, argv: list[str]) -> tuple[int, str]:
        """Play a call of the held heads' profile."""
        failing = self.hermes_answers.get(tuple(argv))
        if failing is not None:
            return failing
        if argv == make():
            if self.profile is not None:
                return 1, "Error: Profile 'sakshi-heads' already exists."
            self.profile = dict(self.own_values)
            return 0, "Profile 'sakshi-heads' created."
        for key in KEYS:
            if argv not in (ask(key), switch_off(key)):
                continue
            if self.profile is None:
                return 1, "Error: Profile 'sakshi-heads' does not exist."
            if argv == switch_off(key):
                self.profile[key] = "false"
                return 0, ""
            return 0, f"{self.profile[key]}\n"
        raise AssertionError(f"an unknown command: {argv}")

    def _installed_by(self, adapter: Adapter, argv: list[str]) -> None:
        """Lay what an install leaves, at the versions its call asked for."""
        asked = argv[-len(adapter.packages):]
        self.lay_adapter(
            adapter, *(entry.rpartition("@")[2] for entry in asked))

    def text(self) -> str:
        """The service's text for this machine as it stands."""
        return service_text(
            str(self.command),
            service_path(self.environment["PATH"], self.adapter), self.log)


@pytest.fixture
def stand(tmp_path) -> StandIn:
    return StandIn(tmp_path)


def test_the_service_is_laid_and_loaded_where_nothing_is(stand, capsys) -> None:
    set_up(stand.machine())

    assert stand.file.read_text(encoding="utf-8") == stand.text()
    assert plistlib.loads(stand.file.read_bytes())["EnvironmentVariables"] == {
        "PATH": f"{stand.state}/adapter/node_modules/.bin:{stand.commands}"}
    assert stand.events == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter),
        bootout(USER), bootstrap(USER, stand.file)]
    assert stand.loaded
    out = capsys.readouterr().out
    assert f"Service: laid, {stand.file}" in out.splitlines()
    assert "Sakshi is starting" in out
    assert str(stand.log) in out
    assert f'"command": {json.dumps(str(stand.command))}' in out
    assert ("sakshi hold <folder> --runtime <runtime> --model <model> "
            "--effort <effort>") in out.splitlines()


def test_a_second_call_leaves_the_file_and_loads_the_service_anew(
        stand, capsys) -> None:
    set_up(stand.machine())
    standing = stand.file.read_bytes()
    stand.events.clear()
    capsys.readouterr()

    set_up(stand.machine())

    out = capsys.readouterr().out
    assert out.splitlines()[:6] == [
        f"Adapter: stood, {stand.adapter}",
        LEFT_ALONE,
        HERMES_LEFT_ALONE,
        f"Head's line: stood, {stand.settings}",
        f"Letters' hook: stood, {stand.settings}",
        f"Service: stood, {stand.file}"]
    assert "Installing" not in out
    assert stand.file.read_bytes() == standing
    assert stand.events == [
        check(CLAUDE, stand.adapter),
        bootout(USER), SLEEP, bootout(USER), bootstrap(USER, stand.file)]
    assert stand.loaded


@pytest.mark.parametrize("kind", ["another PATH", "no UTF-8"])
def test_a_file_that_differs_is_corrected(stand, capsys, kind) -> None:
    stand.file.parent.mkdir(parents=True)
    if kind == "another PATH":
        stand.file.write_text(
            service_text(str(stand.command), "/another", stand.log),
            encoding="utf-8")
    else:
        stand.file.write_bytes(b"\xff\xfe")

    set_up(stand.machine())

    assert f"Service: corrected, {stand.file}" in (
        capsys.readouterr().out.splitlines())
    assert stand.file.read_text(encoding="utf-8") == stand.text()


def test_a_living_sakshi_is_not_stopped_and_the_restart_is_named(
        stand, capsys) -> None:
    stand.living = True

    set_up(stand.machine())

    assert stand.file.read_text(encoding="utf-8") == stand.text()
    assert stand.events == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter)]
    out = capsys.readouterr().out
    assert ("Sakshi is running and goes on as he is. To start him anew, call "
            "sakshi setup --restart in a terminal; it cuts a turn that does "
            "not end in time.") in out.splitlines()
    assert "launchctl" not in out
    assert "Sakshi is starting" not in out


def test_the_service_is_loaded_once_the_unloading_has_ended(stand) -> None:
    stand.bootout_answers = [(0, ""), (36, "in progress"), (3, "not there")]

    set_up(stand.machine())

    assert stand.events == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter),
        bootout(USER), SLEEP, bootout(USER), SLEEP, bootout(USER),
        bootstrap(USER, stand.file)]


def test_a_service_that_cannot_be_loaded_is_told_and_its_file_stays(
        stand) -> None:
    stand.bootstrap_answer = (125, "Domain does not support this action")

    with pytest.raises(SystemExit) as failed:
        set_up(stand.machine())

    assert "125" in str(failed.value)
    assert "Domain does not support this action" in str(failed.value)
    assert stand.file.read_text(encoding="utf-8") == stand.text()


@pytest.mark.parametrize("cause, word", [
    ("no sakshi on the PATH", "uv tool update-shell"),
    ("no PATH", "uv tool update-shell"),
    ("no node", "node is not on the PATH"),
    ("no npm", "npm is not on the PATH"),
    ("no node and npm", "node and npm are not on the PATH"),
    ("sakshi.json", "sakshi.json"),
    ("heads.json", "heads.json"),
])
def test_a_refused_set_up_lays_nothing(
        stand, tmp_path, monkeypatch, cause, word) -> None:
    if cause == "no sakshi on the PATH":
        empty = tmp_path / "empty"
        empty.mkdir()
        stand.environment["PATH"] = str(empty)
    elif cause == "no PATH":
        del stand.environment["PATH"]
        # the process's own PATH holds one, so a look there would be seen
        monkeypatch.setenv("PATH", str(stand.commands))
    elif cause.startswith("no "):
        for name in cause.removeprefix("no ").split(" and "):
            (stand.commands / name).unlink()
    else:
        (stand.state / cause).write_text("{", encoding="utf-8")

    with pytest.raises(SystemExit) as refused:
        set_up(stand.machine())

    assert word in str(refused.value)
    assert not stand.file.exists()
    assert not stand.settings.exists()
    assert not stand.adapter.exists()
    assert stand.events == []


def test_a_file_in_the_place_of_the_agents_folder_is_told(stand) -> None:
    stand.file.parent.parent.mkdir(parents=True)
    stand.file.parent.write_text("", encoding="utf-8")

    with pytest.raises(SystemExit) as failed:
        set_up(stand.machine())

    assert str(stand.file) in str(failed.value)
    assert stand.events == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter)]


def test_a_living_sakshi_is_started_anew(stand, capsys) -> None:
    set_up(stand.machine())
    stand.living = True
    stand.pid = 100
    files = (stand.file, stand.settings, stand.adapter / "package.json")
    standing = [file.read_bytes() for file in files]
    stand.events.clear()
    capsys.readouterr()

    start_anew(stand.machine())

    assert stand.events == [
        OBSERVE, bootout(USER), SLEEP, bootout(USER),
        bootstrap(USER, stand.file), OBSERVE]
    assert stand.loaded
    assert capsys.readouterr().out.splitlines() == [
        ENDING, f"Sakshi was started anew. His log is {stand.log}"]
    assert [file.read_bytes() for file in files] == standing


@pytest.mark.parametrize("cause, word", [
    ("a held head", "call it from a terminal"),
    ("no service", "sakshi setup"),
    ("sakshi.json", "sakshi.json"),
    ("heads.json", "heads.json"),
])
def test_a_refused_restart_ends_no_living_sakshi(stand, cause, word) -> None:
    set_up(stand.machine())
    stand.living = True
    stand.events.clear()
    if cause == "a held head":
        stand.environment["SAKSHI_HEAD"] = "/repository/architects/person/01"
    elif cause == "no service":
        stand.file.unlink()
    else:
        (stand.state / cause).write_text("{", encoding="utf-8")

    with pytest.raises(SystemExit) as refused:
        start_anew(stand.machine())

    assert word in str(refused.value)
    assert stand.events == []
    assert stand.loaded
    assert stand.living


def test_no_sakshi_is_started_beside_one_started_by_hand(
        stand, capsys) -> None:
    set_up(stand.machine())
    stand.by_hand = True
    stand.events.clear()
    capsys.readouterr()

    with pytest.raises(SystemExit) as stopped:
        start_anew(stand.machine())

    assert "still running" in str(stopped.value)
    assert "sakshi setup --restart" in str(stopped.value)
    assert stand.events == [OBSERVE]
    assert capsys.readouterr().out == ""

    stand.by_hand = False
    stand.events.clear()
    start_anew(stand.machine())

    assert stand.events == [
        OBSERVE, bootout(USER), SLEEP, bootout(USER),
        bootstrap(USER, stand.file), OBSERVE]
    assert capsys.readouterr().out.splitlines() == [
        f"Sakshi was started anew. His log is {stand.log}"]


def test_restart_checks_the_lock_again_after_unload(stand, capsys) -> None:
    set_up(stand.machine())
    stand.events.clear()
    capsys.readouterr()
    stand.pid = 100
    stand.living = True
    stand.lock_after_unload = True

    with pytest.raises(SystemExit, match="still running although the service is gone"):
        start_anew(stand.machine())

    assert stand.events == [OBSERVE, bootout(USER), SLEEP, bootout(USER)]
    assert capsys.readouterr().out.splitlines() == [ENDING]


def test_restart_reports_failed_initial_observation_before_unload(stand) -> None:
    set_up(stand.machine())
    stand.events.clear()
    stand.initial_observation_error = (112, "Could not find domain for user gui: 501")

    with pytest.raises(SystemExit, match="Could not find domain") as failed:
        start_anew(stand.machine())

    assert str(stand.log) in str(failed.value)
    assert stand.events == [OBSERVE]


@pytest.mark.parametrize("probes_before_failure", [0, 1, 2],
                         ids=["before-unload", "before-bootstrap", "polling"])
def test_restart_reports_failed_lock_probe(
        stand, capsys, probes_before_failure) -> None:
    set_up(stand.machine())
    stand.events.clear()
    capsys.readouterr()
    stand.pid = 100
    stand.samples = [(True, 200, True, 0)]
    lock = stand.state / "sakshi.lock"
    stand.lock_answers = [
        *[True, False][:probes_before_failure],
        SystemExit(f"Cannot probe Sakshi's lock file {lock}: No locks available"),
    ]

    with pytest.raises(SystemExit, match="No locks available") as failed:
        start_anew(stand.machine())

    assert str(lock) in str(failed.value)
    assert str(stand.log) in str(failed.value)
    expected_events = [OBSERVE]
    if probes_before_failure >= 1:
        expected_events.extend([bootout(USER), SLEEP, bootout(USER)])
    if probes_before_failure == 2:
        expected_events.extend([bootstrap(USER, stand.file), OBSERVE])
    assert stand.events == expected_events
    assert capsys.readouterr().out.splitlines() == (
        [ENDING] if probes_before_failure else [])


def test_restart_waits_for_a_new_pid_with_the_lock(stand, capsys) -> None:
    set_up(stand.machine())
    stand.events.clear()
    capsys.readouterr()
    stand.pid = 100
    stand.living = True
    stand.samples = [
        (False, None, False, 0),
        (True, None, False, 0.5),
        (True, 100, True, 0),
        (True, 200, False, 0),
        (True, 200, True, 0),
    ]

    start_anew(stand.machine())

    assert stand.events == [
        OBSERVE, bootout(USER), SLEEP, bootout(USER), bootstrap(USER, stand.file),
        OBSERVE, SLEEP, OBSERVE, SLEEP, OBSERVE, SLEEP, OBSERVE, SLEEP, OBSERVE]
    assert stand.observation_timeouts == [None, 120, 119, 117.5, 116.5, 115.5]
    assert capsys.readouterr().out.splitlines() == [
        ENDING, f"Sakshi was started anew. His log is {stand.log}"]


def test_a_pid_seen_with_a_free_lock_is_not_a_prior_holder(stand, capsys) -> None:
    set_up(stand.machine())
    capsys.readouterr()
    stand.pid = 200
    stand.samples = [(True, 200, False, 0), (True, 200, True, 0)]

    start_anew(stand.machine())

    assert stand.observation_timeouts == [None, 120, 119]
    assert capsys.readouterr().out.splitlines() == [
        f"Sakshi was started anew. His log is {stand.log}"]


@pytest.mark.parametrize("pid, living, cost", [
    (None, False, 119.5),
    (200, True, 120),
])
def test_restart_rejects_startup_at_the_deadline(
        stand, capsys, pid, living, cost) -> None:
    set_up(stand.machine())
    stand.events.clear()
    capsys.readouterr()
    stand.samples = [(True, pid, living, cost)]

    with pytest.raises(SystemExit, match="120 seconds") as expired:
        start_anew(stand.machine())

    assert str(stand.log) in str(expired.value)
    assert stand.observation_timeouts == [None, 120]
    assert stand.now == 121
    assert stand.events == [
        OBSERVE, bootout(USER), SLEEP, bootout(USER), bootstrap(USER, stand.file),
        OBSERVE, *([SLEEP] if cost < 120 else [])]
    assert capsys.readouterr().out == ""


def test_a_restart_loads_nothing_where_the_unloading_fails(stand) -> None:
    set_up(stand.machine())
    stand.events.clear()
    stand.bootout_answers = [(1, "Operation not permitted")]

    with pytest.raises(SystemExit) as failed:
        start_anew(stand.machine())

    assert "ended with 1" in str(failed.value)
    assert "Operation not permitted" in str(failed.value)
    assert bootstrap(USER, stand.file) not in stand.events


def test_the_way_back_unloads_the_service_and_removes_its_file(
        stand, capsys) -> None:
    set_up(stand.machine())
    stand.living = True
    capsys.readouterr()

    take_away(stand.machine())

    assert capsys.readouterr().out.splitlines() == [
        ENDING, f"Service: taken away, {stand.file}",
        f"Head's line: taken away, {stand.settings}",
        f"Letters' hook: taken away, {stand.settings}",
        f"Adapter: taken away, {stand.adapter}",
        f"Codex's adapter: not there, {stand.codex_adapter}"]
    assert not stand.file.exists()
    assert not stand.adapter.exists()
    assert not stand.loaded

    take_away(stand.machine())

    assert capsys.readouterr().out.splitlines() == [
        f"Service: not there, {stand.file}",
        f"Head's line: not there, {stand.settings}",
        f"Letters' hook: not there, {stand.settings}",
        f"Adapter: not there, {stand.adapter}",
        f"Codex's adapter: not there, {stand.codex_adapter}"]


@pytest.mark.parametrize("login_file", [False, True])
def test_the_way_back_finishes_without_a_login_domain(stand, capsys, login_file):
    stand.lay_settings(STANDING.encode())
    stand.adapter.mkdir()
    if login_file:
        stand.file.parent.mkdir(parents=True)
        stand.file.write_text(stand.text())
    stand.bootout_answers = [(125, "Domain does not support specified action")]

    take_away(stand.machine())

    done = "taken away" if login_file else "not there"
    assert capsys.readouterr().out.splitlines() == [
        f"Service: {done}, {stand.file}",
        f"Head's line: taken away, {stand.settings}",
        f"Letters' hook: taken away, {stand.settings}",
        f"Adapter: taken away, {stand.adapter}",
        f"Codex's adapter: not there, {stand.codex_adapter}",
    ]
    assert stand.events == [bootout(USER)]
    assert not stand.file.exists()
    assert not stand.adapter.exists()
    assert json.loads(stand.settings.read_text()) == {"model": "opus"}


def test_the_way_back_keeps_the_file_of_a_service_that_may_be_loaded(
        stand, capsys) -> None:
    set_up(stand.machine())
    settings = stand.settings.read_bytes()
    capsys.readouterr()
    stand.bootout_answers = [(1, "Operation not permitted")]

    with pytest.raises(SystemExit) as failed:
        take_away(stand.machine())

    assert "ended with 1" in str(failed.value)
    assert "Operation not permitted" in str(failed.value)
    assert stand.file.read_text(encoding="utf-8") == stand.text()
    assert stand.settings.read_bytes() == settings
    assert (stand.adapter / "package.json").exists()
    assert "taken away" not in capsys.readouterr().out


def test_the_way_back_is_refused_in_a_held_head(stand) -> None:
    set_up(stand.machine())
    standing = stand.file.read_bytes()
    settings = stand.settings.read_bytes()
    stand.events.clear()
    stand.environment["SAKSHI_HEAD"] = "/repository/architects/person/01"

    with pytest.raises(SystemExit):
        take_away(stand.machine())

    assert stand.events == []
    assert stand.file.read_bytes() == standing
    assert stand.settings.read_bytes() == settings
    assert (stand.adapter / "package.json").exists()


def test_all_is_laid_in_its_order_where_no_settings_are(
        stand, capsys) -> None:
    set_up(stand.machine())

    assert json.loads(stand.settings.read_bytes()) == {
        "hooks": {"SessionStart": [GROUP], "PreToolUse": [LETTERS_GROUP]}}
    assert stat.S_IMODE(stand.settings.stat().st_mode) == 0o600
    assert capsys.readouterr().out.splitlines()[:7] == [
        INSTALLING,
        f"Adapter: laid, {stand.adapter}",
        LEFT_ALONE,
        HERMES_LEFT_ALONE,
        f"Head's line: laid, {stand.settings}",
        f"Letters' hook: laid, {stand.settings}",
        f"Service: laid, {stand.file}"]


def test_settings_behind_a_link_are_changed_where_they_lie(
        stand, tmp_path) -> None:
    target = tmp_path / "elsewhere" / "claude.json"
    target.parent.mkdir()
    target.write_text('{"model": "opus"}', encoding="utf-8")
    target.chmod(0o640)
    stand.settings.parent.mkdir()
    stand.settings.symlink_to(target)

    set_up(stand.machine())

    assert stand.settings.is_symlink()
    assert stand.settings.readlink() == target
    assert not target.is_symlink()
    assert json.loads(target.read_bytes()) == {
        "model": "opus",
        "hooks": {"SessionStart": [GROUP], "PreToolUse": [LETTERS_GROUP]}}
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


def test_settings_whose_line_stands_are_not_written(stand, capsys) -> None:
    standing = STANDING.encode("utf-8")
    stand.lay_settings(standing)
    long_past = 1_000_000_000_000_000_000
    os.utime(stand.settings, ns=(long_past, long_past))

    set_up(stand.machine())

    lines = capsys.readouterr().out.splitlines()
    assert f"Head's line: stood, {stand.settings}" in lines
    assert f"Letters' hook: stood, {stand.settings}" in lines
    assert stand.settings.read_bytes() == standing
    assert stand.settings.stat().st_mtime_ns == long_past


def test_the_letters_hook_is_laid_beside_a_line_that_stands(
        stand, capsys) -> None:
    stand.lay_settings(json.dumps(
        {"hooks": {"SessionStart": [GROUP]}, "model": "opus"}).encode())

    set_up(stand.machine())

    lines = capsys.readouterr().out.splitlines()
    assert f"Head's line: stood, {stand.settings}" in lines
    assert f"Letters' hook: laid, {stand.settings}" in lines
    assert json.loads(stand.settings.read_bytes()) == {
        "hooks": {"SessionStart": [GROUP], "PreToolUse": [LETTERS_GROUP]},
        "model": "opus"}


@pytest.mark.parametrize("event, moment, head_line, letters_hook", [
    ("SessionStart", "session-start", "corrected", "laid"),
    ("PreToolUse", "letter", "laid", "corrected"),
], ids=["head's line", "letters' hook"])
def test_a_line_by_another_path_is_corrected(
        stand, capsys, event, moment, head_line, letters_hook) -> None:
    hook = {"type": "command", "command": f"/tools/sakshi hook {moment}"}
    stand.lay_settings(json.dumps(
        {"hooks": {event: [{"hooks": [hook]}]}}).encode())

    set_up(stand.machine())

    lines = capsys.readouterr().out.splitlines()
    assert f"Head's line: {head_line}, {stand.settings}" in lines
    assert f"Letters' hook: {letters_hook}, {stand.settings}" in lines
    assert json.loads(stand.settings.read_bytes()) == {
        "hooks": {"SessionStart": [GROUP], "PreToolUse": [LETTERS_GROUP]}}


@BAD_BYTES
def test_settings_that_cannot_be_read_refuse_the_set_up(stand, bad) -> None:
    stand.lay_settings(bad)

    with pytest.raises(SystemExit) as refused:
        set_up(stand.machine())

    assert str(stand.settings) in str(refused.value)
    assert not stand.file.exists()
    assert not stand.adapter.exists()
    assert stand.events == []
    assert stand.settings.read_bytes() == bad


@BAD_BYTES
def test_settings_that_cannot_be_read_refuse_the_way_back(stand, bad) -> None:
    set_up(stand.machine())
    stand.lay_settings(bad)
    stand.events.clear()

    with pytest.raises(SystemExit) as refused:
        take_away(stand.machine())

    assert str(stand.settings) in str(refused.value)
    assert stand.file.read_text(encoding="utf-8") == stand.text()
    assert stand.loaded
    assert stand.events == []
    assert stand.settings.read_bytes() == bad
    assert (stand.adapter / "package.json").exists()


def test_the_way_back_leaves_the_persons_settings_as_they_were(stand) -> None:
    settings = (
        b'{"env": {"A": "1"}, "hooks": {"SessionStart": [{"matcher": '
        b'"startup", "hooks": [{"type": "command", "command": "greet"}]}], '
        b'"Stop": [{"hooks": [{"type": "command", "command": "say done"}]}]}, '
        b'"model": "opus"}')
    stand.lay_settings(settings)

    set_up(stand.machine())

    laid = json.loads(stand.settings.read_bytes())
    assert laid["hooks"]["SessionStart"][-1] == GROUP
    assert laid["hooks"]["PreToolUse"] == [LETTERS_GROUP]

    take_away(stand.machine())

    assert json.loads(stand.settings.read_bytes()) == json.loads(settings)


def test_the_line_stays_under_a_sakshi_started_by_hand(stand, capsys) -> None:
    set_up(stand.machine())
    settings = stand.settings.read_bytes()
    stand.by_hand = True
    capsys.readouterr()

    with pytest.raises(SystemExit) as stopped:
        take_away(stand.machine())

    assert "still running" in str(stopped.value)
    assert ("so the head's line, the letters' hook and the adapters stay"
            in str(stopped.value))
    assert not stand.file.exists()
    assert not stand.loaded
    out = capsys.readouterr().out
    assert f"Service: taken away, {stand.file}" in out.splitlines()
    assert "Head's line" not in out
    assert "Letters' hook" not in out
    assert "Adapter" not in out
    assert "Codex's adapter" not in out
    assert stand.settings.read_bytes() == settings
    assert (stand.adapter / "package.json").exists()

    stand.by_hand = False
    take_away(stand.machine())

    assert capsys.readouterr().out.splitlines() == [
        f"Service: not there, {stand.file}",
        f"Head's line: taken away, {stand.settings}",
        f"Letters' hook: taken away, {stand.settings}",
        f"Adapter: taken away, {stand.adapter}",
        f"Codex's adapter: not there, {stand.codex_adapter}"]
    assert b"sakshi hook session-start" not in stand.settings.read_bytes()
    assert b"sakshi hook letter" not in stand.settings.read_bytes()
    assert not stand.adapter.exists()


def test_an_adapter_at_another_version_is_corrected(stand, capsys) -> None:
    stand.lay_adapter(CLAUDE, "1.2.3")

    set_up(stand.machine())

    assert f"Adapter: corrected, {stand.adapter}" in (
        capsys.readouterr().out.splitlines())
    assert stand.events[:2] == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter)]
    package = json.loads((stand.adapter / "package.json").read_bytes())
    assert package["dependencies"] == dict(CLAUDE.packages)


def test_an_adapter_without_its_claude_is_told_and_installed_again(
        stand, capsys) -> None:
    stand.npm_brings_claude = False

    with pytest.raises(SystemExit) as failed:
        set_up(stand.machine())

    assert "ended with 1" in str(failed.value)
    assert "the Claude of this platform is missing" in str(failed.value)
    assert "the same call of sakshi setup installs it again" in (
        str(failed.value))
    assert stand.events == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter)]
    assert not stand.settings.exists()
    assert not stand.file.exists()
    assert "Adapter:" not in capsys.readouterr().out

    stand.npm_brings_claude = True
    stand.events.clear()
    set_up(stand.machine())

    assert stand.events[:3] == [
        check(CLAUDE, stand.adapter), install(CLAUDE, stand.adapter),
        check(CLAUDE, stand.adapter)]
    assert f"Adapter: corrected, {stand.adapter}" in (
        capsys.readouterr().out.splitlines())


def test_an_npm_that_fails_is_told_and_nothing_more_is_laid(stand) -> None:
    stand.npm_answer = (243, "npm error code EACCES")

    with pytest.raises(SystemExit) as failed:
        set_up(stand.machine())

    assert "npm ended with 243" in str(failed.value)
    assert "npm error code EACCES" in str(failed.value)
    assert stand.events == [install(CLAUDE, stand.adapter)]
    assert not stand.settings.exists()
    assert not stand.file.exists()


def test_codexs_adapter_is_laid_where_codex_is_on_the_path(
        stand, capsys) -> None:
    stand.lay_codex_command()

    set_up(stand.machine())

    assert stand.events == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter),
        install(CODEX, stand.codex_adapter),
        check(CODEX, stand.codex_adapter),
        bootout(USER), bootstrap(USER, stand.file)]
    assert capsys.readouterr().out.splitlines()[:8] == [
        INSTALLING,
        f"Adapter: laid, {stand.adapter}",
        INSTALLING,
        f"Codex's adapter: laid, {stand.codex_adapter}",
        HERMES_LEFT_ALONE,
        f"Head's line: laid, {stand.settings}",
        f"Letters' hook: laid, {stand.settings}",
        f"Service: laid, {stand.file}"]
    assert plistlib.loads(stand.file.read_bytes())["EnvironmentVariables"] == {
        "PATH": f"{stand.state}/adapter/node_modules/.bin:{stand.commands}"}

    stand.events.clear()
    set_up(stand.machine())

    out = capsys.readouterr().out
    assert out.splitlines()[:2] == [
        f"Adapter: stood, {stand.adapter}",
        f"Codex's adapter: stood, {stand.codex_adapter}"]
    assert "Installing" not in out
    assert stand.events == [
        check(CLAUDE, stand.adapter), check(CODEX, stand.codex_adapter),
        bootout(USER), SLEEP, bootout(USER), bootstrap(USER, stand.file)]


def test_codexs_adapter_is_left_alone_where_there_is_no_codex(
        stand, capsys) -> None:
    set_up(stand.machine())

    assert LEFT_ALONE in capsys.readouterr().out.splitlines()
    assert stand.events == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter),
        bootout(USER), bootstrap(USER, stand.file)]
    assert not stand.codex_adapter.exists()
    assert json.loads(stand.settings.read_bytes()) == {
        "hooks": {"SessionStart": [GROUP], "PreToolUse": [LETTERS_GROUP]}}
    assert stand.file.read_text(encoding="utf-8") == stand.text()
    assert stand.loaded


def test_codexs_adapter_that_is_there_is_corrected_where_there_is_no_codex(
        stand, capsys) -> None:
    stand.lay_adapter(CODEX, "1.2.3", "0.1.0")

    set_up(stand.machine())

    assert f"Codex's adapter: corrected, {stand.codex_adapter}" in (
        capsys.readouterr().out.splitlines())
    assert stand.events[2:4] == [
        install(CODEX, stand.codex_adapter),
        check(CODEX, stand.codex_adapter)]
    package = json.loads((stand.codex_adapter / "package.json").read_bytes())
    assert package["dependencies"] == {
        "@agentclientprotocol/codex-acp": "2.16.1",
        "@openai/codex": "0.178.0"}


def test_codexs_adapter_without_its_codex_is_told_and_installed_again(
        stand, capsys) -> None:
    stand.lay_codex_command()
    stand.npm_brings_codex = False

    with pytest.raises(SystemExit) as failed:
        set_up(stand.machine())

    assert "codex ended with 1" in str(failed.value)
    assert "the Codex of this platform is missing" in str(failed.value)
    assert str(stand.codex_adapter) in str(failed.value)
    assert stand.events == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter),
        install(CODEX, stand.codex_adapter),
        check(CODEX, stand.codex_adapter)]
    out = capsys.readouterr().out
    assert f"Adapter: laid, {stand.adapter}" in out.splitlines()
    assert "Codex's adapter" not in out
    assert not stand.settings.exists()
    assert not stand.file.exists()

    stand.npm_brings_codex = True
    stand.events.clear()
    set_up(stand.machine())

    assert stand.events[:4] == [
        check(CLAUDE, stand.adapter), check(CODEX, stand.codex_adapter),
        install(CODEX, stand.codex_adapter),
        check(CODEX, stand.codex_adapter)]
    assert f"Codex's adapter: corrected, {stand.codex_adapter}" in (
        capsys.readouterr().out.splitlines())


def test_the_way_back_takes_both_adapters_away(stand, capsys) -> None:
    stand.lay_codex_command()
    set_up(stand.machine())
    capsys.readouterr()

    take_away(stand.machine())

    assert capsys.readouterr().out.splitlines() == [
        f"Service: taken away, {stand.file}",
        f"Head's line: taken away, {stand.settings}",
        f"Letters' hook: taken away, {stand.settings}",
        f"Adapter: taken away, {stand.adapter}",
        f"Codex's adapter: taken away, {stand.codex_adapter}"]
    assert not stand.adapter.exists()
    assert not stand.codex_adapter.exists()

    take_away(stand.machine())

    assert capsys.readouterr().out.splitlines() == [
        f"Service: not there, {stand.file}",
        f"Head's line: not there, {stand.settings}",
        f"Letters' hook: not there, {stand.settings}",
        f"Adapter: not there, {stand.adapter}",
        f"Codex's adapter: not there, {stand.codex_adapter}"]


def test_the_way_back_leaves_the_rest_of_the_state_directory(stand) -> None:
    rest = {"heads.json": b'{"heads": []}', "sakshi.json": b"{}",
            "sakshi.log": b"a line\n"}
    for name, data in rest.items():
        (stand.state / name).write_bytes(data)

    set_up(stand.machine())
    take_away(stand.machine())

    assert sorted(os.listdir(stand.state)) == sorted(rest)
    for name, data in rest.items():
        assert (stand.state / name).read_bytes() == data


def hermes_calls(stand: StandIn) -> list[object]:
    """The calls of `hermes` among what `run` was given, in their order."""
    return [event for event in stand.events
            if isinstance(event, list) and event[0] == "hermes"]


def test_a_profile_is_made_where_there_is_none(stand, capsys) -> None:
    stand.lay_hermes_command()

    set_up(stand.machine())

    first, second, third = KEYS
    assert stand.events == [
        install(CLAUDE, stand.adapter), check(CLAUDE, stand.adapter),
        ask(first), make(), ask(first), switch_off(first),
        ask(second), switch_off(second),
        ask(third), switch_off(third),
        bootout(USER), bootstrap(USER, stand.file)]
    assert "--no-alias" in stand.events[3]
    assert capsys.readouterr().out.splitlines()[:7] == [
        INSTALLING,
        f"Adapter: laid, {stand.adapter}",
        LEFT_ALONE,
        "Hermes's profile: laid, sakshi-heads",
        f"Head's line: laid, {stand.settings}",
        f"Letters' hook: laid, {stand.settings}",
        f"Service: laid, {stand.file}"]
    assert stand.profile == dict.fromkeys(KEYS, "false")


def test_a_key_that_a_new_profile_has_off_is_not_set(stand, capsys) -> None:
    stand.lay_hermes_command()
    first, second, third = KEYS
    stand.own_values[second] = "false"

    set_up(stand.machine())

    assert hermes_calls(stand) == [
        ask(first), make(), ask(first), switch_off(first),
        ask(second),
        ask(third), switch_off(third)]
    assert "Hermes's profile: laid, sakshi-heads" in (
        capsys.readouterr().out.splitlines())


@pytest.mark.parametrize("wrong", KEYS)
def test_a_key_that_is_not_off_is_set_alone(stand, capsys, wrong) -> None:
    stand.lay_hermes_command()
    stand.profile = dict.fromkeys(KEYS, "false")
    stand.profile[wrong] = "true"

    set_up(stand.machine())

    expected = []
    for key in KEYS:
        expected.append(ask(key))
        if key == wrong:
            expected.append(switch_off(key))
    assert hermes_calls(stand) == expected
    assert "Hermes's profile: corrected, sakshi-heads" in (
        capsys.readouterr().out.splitlines())
    assert stand.profile == dict.fromkeys(KEYS, "false")


@pytest.mark.parametrize("from_before", ["a profile", "a set-up that laid it"])
def test_a_profile_as_it_should_be_is_only_asked(
        stand, capsys, from_before) -> None:
    stand.lay_hermes_command()
    if from_before == "a profile":
        stand.profile = dict.fromkeys(KEYS, "false")
    else:
        set_up(stand.machine())
        stand.events.clear()
        capsys.readouterr()

    set_up(stand.machine())

    assert hermes_calls(stand) == [ask(key) for key in KEYS]
    assert "Hermes's profile: stood, sakshi-heads" in (
        capsys.readouterr().out.splitlines())


def test_the_profile_is_left_alone_where_there_is_no_hermes(
        stand, capsys) -> None:
    set_up(stand.machine())

    assert HERMES_LEFT_ALONE in capsys.readouterr().out.splitlines()
    assert hermes_calls(stand) == []
    assert stand.profile is None


@pytest.mark.parametrize(
    "call", [make(), switch_off(KEYS[1])], ids=["making", "setting"])
def test_a_hermes_that_fails_is_told_and_nothing_more_is_laid(
        stand, capsys, call) -> None:
    stand.lay_hermes_command()
    stand.hermes_answers[tuple(call)] = (2, "Error: the disk is full")

    with pytest.raises(SystemExit) as failed:
        set_up(stand.machine())

    assert "hermes ended with 2" in str(failed.value)
    assert "Error: the disk is full" in str(failed.value)
    assert stand.events[-1] == call
    out = capsys.readouterr().out
    assert "Hermes's profile:" not in out
    assert "Head's line" not in out
    assert "Letters' hook" not in out
    assert not stand.settings.exists()
    assert not stand.file.exists()
    assert not stand.loaded


@pytest.mark.parametrize("has_hermes", [True, False], ids=["hermes", "none"])
def test_the_way_back_leaves_the_profile(stand, capsys, has_hermes) -> None:
    if has_hermes:
        stand.lay_hermes_command()
    stand.profile = dict.fromkeys(KEYS, "false")
    set_up(stand.machine())
    stand.events.clear()
    capsys.readouterr()

    take_away(stand.machine())

    lines = capsys.readouterr().out.splitlines()
    if has_hermes:
        assert lines[-1] == PROFILE_LEFT
    else:
        assert not any(line.startswith("Hermes") for line in lines)
    assert hermes_calls(stand) == []
    assert stand.profile == dict.fromkeys(KEYS, "false")


@pytest.mark.parametrize("act", [start_anew, take_away])
def test_an_act_that_ends_the_service_is_refused_in_a_hermes_head(
        stand, act) -> None:
    set_up(stand.machine())
    standing = stand.file.read_bytes()
    settings = stand.settings.read_bytes()
    stand.events.clear()
    stand.environment["HERMES_HOME"] = str(
        stand.home / ".hermes/profiles/sakshi-heads")

    with pytest.raises(SystemExit) as refused:
        act(stand.machine())

    assert "call it from a terminal" in str(refused.value)
    assert stand.events == []
    assert stand.file.read_bytes() == standing
    assert stand.settings.read_bytes() == settings


@pytest.mark.parametrize("act", [start_anew, take_away])
def test_an_act_that_ends_the_service_goes_through_in_another_profile(
        stand, act) -> None:
    set_up(stand.machine())
    stand.events.clear()
    stand.environment["HERMES_HOME"] = str(
        stand.home / ".hermes/profiles/another")

    act(stand.machine())

    assert bootout(USER) in stand.events


def test_a_command_gives_its_status_and_both_its_outputs() -> None:
    program = ("import sys; sys.stdout.write('first'); "
               "sys.stderr.write('second'); sys.exit(3)")

    status, output = run_command([sys.executable, "-I", "-c", program])

    assert status == 3
    assert "first" in output
    assert "second" in output


def test_a_command_that_cannot_be_started_gives_127(tmp_path) -> None:
    status, output = run_command([str(tmp_path / "absent")])

    assert status == 127
    assert output != ""
