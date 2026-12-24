"""The adapter, the head's line and the service that starts Sakshi are laid,
corrected and taken away, and the service is loaded and started anew, on a
stand-in for the machine: its home with Claude's settings, its state directory
and its folder of commands lie under the test's own directory, and `npm`, the
adapter and `launchctl` are played by a function. No test reaches the real
ones."""

import json
import os
import plistlib
import stat
import sys
from pathlib import Path

import pytest

from sakshi.adapter import PACKAGE, VERSION, check, install, service_path
from sakshi.login_service import (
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
SLEEP = "sleep"
ENDING = "Ending the service, which can take a minute"
INSTALLING = "Installing the adapter, which can take some minutes"

GROUP = {"hooks": [{
    "type": "command",
    "command": '[ -n "$SAKSHI_HEAD" ] && sakshi hook session-start || true'}]}

# settings in which the line stands, with no space and no newline at the end
STANDING = (r'{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":'
            r'"[ -n \"$SAKSHI_HEAD\" ] && sakshi hook session-start || true"}'
            r']}]},"model":"opus"}')

# settings that cannot be read as such
BAD_BYTES = pytest.mark.parametrize(
    "bad", [b"{", b'{"model": "\xff"}'], ids=["no JSON", "no UTF-8"])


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
        self.events: list[object] = []
        # the answers of `bootout` laid one by one, given before the played ones
        self.bootout_answers: list[tuple[int, str]] = []
        # the failing answer of `bootstrap`, where a test lays one
        self.bootstrap_answer: tuple[int, str] | None = None
        # the failing answer of `npm`, where a test lays one
        self.npm_answer: tuple[int, str] | None = None
        # whether npm brings the Claude the adapter carries, and whether that
        # Claude is there
        self.npm_brings_claude = True
        self.claude = False
        self.adapter = self.state / "adapter"
        self.file = service_file(self.home)
        self.settings = self.home / ".claude/settings.json"

    def lay_settings(self, data: bytes) -> None:
        self.settings.parent.mkdir(exist_ok=True)
        self.settings.write_bytes(data)

    def lay_adapter(self, version: str) -> None:
        """What npm leaves in the adapter's folder, at a version."""
        (self.adapter / "node_modules/.bin").mkdir(parents=True, exist_ok=True)
        (self.adapter / "package.json").write_text(
            json.dumps({"dependencies": {PACKAGE: version}}), encoding="utf-8")

    def machine(self) -> Machine:
        return Machine(
            home=self.home, user=USER, environment=self.environment,
            state=self.state, log=self.log,
            living=lambda: self.living or self.by_hand,
            run=self.run, sleep=self.sleep)

    def sleep(self, seconds: float) -> None:
        self.events.append(SLEEP)
        if self.events.count(SLEEP) > 5:
            raise AssertionError("the unloading never ended")

    def run(self, argv) -> tuple[int, str]:
        argv = list(argv)
        self.events.append(argv)
        if argv == install(self.adapter):
            if self.npm_answer is not None:
                return self.npm_answer
            self.lay_adapter(argv[-1].rpartition("@")[2])
            self.claude = self.npm_brings_claude
            return 0, ""
        if argv == check(self.adapter):
            if self.claude:
                return 0, "1.2.3 (Claude Code)"
            return 1, "the Claude of this platform is missing"
        if argv == bootout(USER):
            if self.bootout_answers:
                return self.bootout_answers.pop(0)
            if not self.loaded:
                return 3, "Boot-out failed: 3: No such process"
            self.loaded = False
            self.living = False
            return 0, ""
        if argv == bootstrap(USER, self.file):
            if self.bootstrap_answer is not None:
                return self.bootstrap_answer
            if self.loaded:
                return 5, "Bootstrap failed: 5: Input/output error"
            self.loaded = True
            return 0, ""
        raise AssertionError(f"an unknown command: {argv}")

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
        install(stand.adapter), check(stand.adapter),
        bootout(USER), bootstrap(USER, stand.file)]
    assert stand.loaded
    out = capsys.readouterr().out
    assert f"Service: laid, {stand.file}" in out.splitlines()
    assert "Sakshi is starting" in out
    assert str(stand.log) in out
    assert f'"command": {json.dumps(str(stand.command))}' in out
    assert "sakshi hold" in out


def test_a_second_call_leaves_the_file_and_loads_the_service_anew(
        stand, capsys) -> None:
    set_up(stand.machine())
    standing = stand.file.read_bytes()
    stand.events.clear()
    capsys.readouterr()

    set_up(stand.machine())

    out = capsys.readouterr().out
    assert out.splitlines()[:3] == [
        f"Adapter: stood, {stand.adapter}",
        f"Head's line: stood, {stand.settings}",
        f"Service: stood, {stand.file}"]
    assert "Installing" not in out
    assert stand.file.read_bytes() == standing
    assert stand.events == [
        check(stand.adapter),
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
    assert stand.events == [install(stand.adapter), check(stand.adapter)]
    out = capsys.readouterr().out
    assert ("Sakshi is running and goes on as she is. To start her anew, call "
            "sakshi setup --restart in a terminal; it cuts a turn that does "
            "not end in time.") in out.splitlines()
    assert "launchctl" not in out
    assert "Sakshi is starting" not in out


def test_the_service_is_loaded_once_the_unloading_has_ended(stand) -> None:
    stand.bootout_answers = [(0, ""), (36, "in progress"), (3, "not there")]

    set_up(stand.machine())

    assert stand.events == [
        install(stand.adapter), check(stand.adapter),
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
    assert stand.events == [install(stand.adapter), check(stand.adapter)]


def test_a_living_sakshi_is_started_anew(stand, capsys) -> None:
    set_up(stand.machine())
    stand.living = True
    files = (stand.file, stand.settings, stand.adapter / "package.json")
    standing = [file.read_bytes() for file in files]
    stand.events.clear()
    capsys.readouterr()

    start_anew(stand.machine())

    assert stand.events == [
        bootout(USER), SLEEP, bootout(USER), bootstrap(USER, stand.file)]
    assert stand.loaded
    assert capsys.readouterr().out.splitlines() == [
        ENDING, f"Sakshi is starting. Her log is {stand.log}"]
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
    assert bootstrap(USER, stand.file) not in stand.events
    assert "Sakshi is starting" not in capsys.readouterr().out

    stand.by_hand = False
    stand.events.clear()
    start_anew(stand.machine())

    assert stand.events == [bootout(USER), bootstrap(USER, stand.file)]
    assert capsys.readouterr().out.splitlines() == [
        f"Sakshi is starting. Her log is {stand.log}"]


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
        f"Adapter: taken away, {stand.adapter}"]
    assert not stand.file.exists()
    assert not stand.adapter.exists()
    assert not stand.loaded

    take_away(stand.machine())

    assert capsys.readouterr().out.splitlines() == [
        f"Service: not there, {stand.file}",
        f"Head's line: not there, {stand.settings}",
        f"Adapter: not there, {stand.adapter}"]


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


def test_the_three_are_laid_in_their_order_where_no_settings_are(
        stand, capsys) -> None:
    set_up(stand.machine())

    assert json.loads(stand.settings.read_bytes()) == {
        "hooks": {"SessionStart": [GROUP]}}
    assert stat.S_IMODE(stand.settings.stat().st_mode) == 0o600
    assert capsys.readouterr().out.splitlines()[:4] == [
        INSTALLING,
        f"Adapter: laid, {stand.adapter}",
        f"Head's line: laid, {stand.settings}",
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
        "model": "opus", "hooks": {"SessionStart": [GROUP]}}
    assert stat.S_IMODE(target.stat().st_mode) == 0o640


def test_settings_whose_line_stands_are_not_written(stand, capsys) -> None:
    standing = STANDING.encode("utf-8")
    stand.lay_settings(standing)
    long_past = 1_000_000_000_000_000_000
    os.utime(stand.settings, ns=(long_past, long_past))

    set_up(stand.machine())

    assert f"Head's line: stood, {stand.settings}" in (
        capsys.readouterr().out.splitlines())
    assert stand.settings.read_bytes() == standing
    assert stand.settings.stat().st_mtime_ns == long_past


def test_a_line_by_another_path_is_corrected(stand, capsys) -> None:
    stand.lay_settings(
        b'{"hooks": {"SessionStart": [{"hooks": [{"type": "command", '
        b'"command": "/tools/sakshi hook session-start"}]}]}}')

    set_up(stand.machine())

    assert f"Head's line: corrected, {stand.settings}" in (
        capsys.readouterr().out.splitlines())
    assert json.loads(stand.settings.read_bytes()) == {
        "hooks": {"SessionStart": [GROUP]}}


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
    assert not stand.file.exists()
    assert not stand.loaded
    out = capsys.readouterr().out
    assert f"Service: taken away, {stand.file}" in out.splitlines()
    assert "Head's line" not in out
    assert "Adapter" not in out
    assert stand.settings.read_bytes() == settings
    assert (stand.adapter / "package.json").exists()

    stand.by_hand = False
    take_away(stand.machine())

    assert capsys.readouterr().out.splitlines() == [
        f"Service: not there, {stand.file}",
        f"Head's line: taken away, {stand.settings}",
        f"Adapter: taken away, {stand.adapter}"]
    assert b"sakshi hook session-start" not in stand.settings.read_bytes()
    assert not stand.adapter.exists()


def test_an_adapter_at_another_version_is_corrected(stand, capsys) -> None:
    stand.lay_adapter("1.2.3")

    set_up(stand.machine())

    assert f"Adapter: corrected, {stand.adapter}" in (
        capsys.readouterr().out.splitlines())
    assert stand.events[:2] == [install(stand.adapter), check(stand.adapter)]
    package = json.loads((stand.adapter / "package.json").read_bytes())
    assert package["dependencies"] == {PACKAGE: VERSION}


def test_an_adapter_without_its_claude_is_told_and_installed_again(
        stand, capsys) -> None:
    stand.npm_brings_claude = False

    with pytest.raises(SystemExit) as failed:
        set_up(stand.machine())

    assert "ended with 1" in str(failed.value)
    assert "the Claude of this platform is missing" in str(failed.value)
    assert "the same call of sakshi setup installs it again" in (
        str(failed.value))
    assert stand.events == [install(stand.adapter), check(stand.adapter)]
    assert not stand.settings.exists()
    assert not stand.file.exists()
    assert "Adapter:" not in capsys.readouterr().out

    stand.npm_brings_claude = True
    stand.events.clear()
    set_up(stand.machine())

    assert stand.events[:3] == [
        check(stand.adapter), install(stand.adapter), check(stand.adapter)]
    assert f"Adapter: corrected, {stand.adapter}" in (
        capsys.readouterr().out.splitlines())


def test_an_npm_that_fails_is_told_and_nothing_more_is_laid(stand) -> None:
    stand.npm_answer = (243, "npm error code EACCES")

    with pytest.raises(SystemExit) as failed:
        set_up(stand.machine())

    assert "npm ended with 243" in str(failed.value)
    assert "npm error code EACCES" in str(failed.value)
    assert stand.events == [install(stand.adapter)]
    assert not stand.settings.exists()
    assert not stand.file.exists()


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
