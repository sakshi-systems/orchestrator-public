"""The system launchd definition and the keeper's acts."""

import plistlib
import shlex
import signal
from pwd import struct_passwd

import pytest

from sakshi.service import KeeperAct, RestartInitiated
from sakshi.system_daemon import SystemDaemon

LABEL = "sakshi-systems.sakshi.person"
TARGET = f"system/{LABEL}"
MISSING = (113, f'Could not find service "{LABEL}" in domain for system')
RUNNING = (0, f"{TARGET} = {{\n\tstate = running\n\tpid = 42\n}}\n")
IDLE = (0, f"{TARGET} = {{\n\tstate = waiting\n}}\n")


@pytest.fixture
def daemon_setup(tmp_path):
    home = tmp_path / "person's home"
    directory = tmp_path / "daemons $(literal)"
    directory.mkdir()
    account = struct_passwd(("person", "", 501, 20, "", str(home), "/bin/zsh"))
    log = home / "state/sakshi.log"
    command = str(home / "bin/$sakshi")

    def build(*, living=False, explicit=False, answer=MISSING, send_signal=None):
        calls = []

        def run(argv, *, timeout=None):
            calls.append((argv, timeout))
            return answer

        daemon = SystemDaemon(account, log, run, lambda: living, explicit,
                              directory, send_signal)
        return daemon, daemon.prepare(command, "/tools:$PATH"), calls

    return build, directory / f"{LABEL}.plist", home, log, command


def test_complete_definition(daemon_setup):
    build, file, home, log, command = daemon_setup
    daemon, definition, _ = build()
    assert daemon.path == file
    assert plistlib.loads(definition.encode()) == {
        "Label": LABEL,
        "UserName": "person",
        "WorkingDirectory": str(home),
        "ProgramArguments": [
            "/bin/sh", "-c", 'exec "$0" --service >> "$1" 2>&1',
            command, str(log),
        ],
        "EnvironmentVariables": {
            "PATH": "/tools:$PATH", "HOME": str(home), "USER": "person",
            "LOGNAME": "person", "SHELL": "/bin/zsh",
        },
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ExitTimeOut": 60,
    }


def test_keeper_commands_preserve_the_definition_and_quote_paths(daemon_setup):
    build, file, _, _, _ = daemon_setup
    daemon, definition, calls = build()
    definition = definition.replace("/tools:$PATH", "/tools:$PATH\nSAKSHI_PLIST\n")
    quoted_file = shlex.quote(str(file))
    end = (
        f"sudo launchctl bootout {TARGET}",
        f"while launchctl print {TARGET} >/dev/null 2>&1; do sleep 1; done",
    )
    start = (*end, f"sudo launchctl bootstrap system {quoted_file}")

    install = daemon.lay(definition)
    assert isinstance(install, KeeperAct)
    assert install.path == file
    assert install.commands == (
        "(",
        f"{{\n    sudo tee {quoted_file} >/dev/null <<'SAKSHI_PLIST_'\n"
        f"{definition}SAKSHI_PLIST_\n}} &&",
        f"sudo chown root:wheel {quoted_file} &&",
        f"sudo chmod 644 {quoted_file} && {{",
        *(f"    {command}" for command in start),
        "}",
        ")",
    )
    assert calls == [(["launchctl", "print", TARGET], None)]
    assert not file.exists()

    file.write_text(definition)
    assert daemon.lay(definition).commands == ("(", *start, ")")
    assert daemon.restart(None, pytest.fail).commands == ("(", *start, ")")
    assert daemon.remove().commands == ("(", *end, f"sudo rm {quoted_file}", ")")
    assert daemon.start(living=False) is None
    assert file.read_text() == definition


@pytest.mark.parametrize("explicit", [False, True])
def test_parsed_comparison_of_path(daemon_setup, explicit):
    build, file, _, _, _ = daemon_setup
    daemon, definition, calls = build(living=True, explicit=explicit, answer=RUNNING)
    standing = plistlib.loads(definition.encode())
    file.write_bytes(plistlib.dumps(standing, fmt=plistlib.FMT_BINARY))
    assert daemon.lay(definition) == "stood"
    standing["EnvironmentVariables"]["PATH"] = "/old"
    file.write_bytes(plistlib.dumps(standing))

    result = daemon.lay(definition)
    if explicit:
        assert isinstance(result, KeeperAct)
        assert "sudo tee " in "\n".join(result.commands)
        assert "ends the running Sakshi" in result.reason
        assert "past the stop bound" in result.reason
        assert calls == [(["launchctl", "print", TARGET], None)]
    else:
        assert result == "stood"
        assert calls == []


@pytest.mark.parametrize("standing", [b"broken plist", b"<plist><dict><", None])
def test_malformed_plist_and_other_environment_changes_require_install(
        daemon_setup, standing):
    build, file, _, _, _ = daemon_setup
    daemon, definition, _ = build(answer=IDLE)
    file.write_bytes(standing if standing is not None else
                     definition.replace("/bin/zsh", "/bin/sh").encode())
    assert "sudo tee " in "\n".join(daemon.lay(definition).commands)


def test_integer_cannot_stand_for_a_nested_boolean(daemon_setup):
    build, file, _, _, _ = daemon_setup
    daemon, definition, _ = build(living=True, answer=RUNNING)
    standing = plistlib.loads(definition.encode())
    standing["KeepAlive"]["SuccessfulExit"] = 0
    file.write_bytes(plistlib.dumps(standing, fmt=plistlib.FMT_BINARY))

    result = daemon.lay(definition)

    assert isinstance(result, KeeperAct)
    assert "sudo tee " in "\n".join(result.commands)


@pytest.mark.parametrize("answer", [MISSING, IDLE])
def test_lay_refuses_to_start_beside_a_hand_started_sakshi(daemon_setup, answer):
    build, _, _, _, _ = daemon_setup
    daemon, definition, _ = build(living=True, answer=answer)
    with pytest.raises(SystemExit, match="started by hand"):
        daemon.lay(definition)


def test_observation_failure_is_reported(daemon_setup):
    build, _, _, log, _ = daemon_setup
    daemon, definition, _ = build(answer=(1, "observation fault"))
    with pytest.raises(SystemExit, match="observation fault") as failure:
        daemon.lay(definition)
    assert str(log) in str(failure.value)


def test_file_read_failure_names_the_file(daemon_setup):
    build, file, _, _, _ = daemon_setup
    daemon, definition, calls = build()
    file.mkdir()
    with pytest.raises(SystemExit, match="Cannot read") as failure:
        daemon.lay(definition)
    assert str(file) in str(failure.value)
    assert calls == []


def test_restart_signals_only_the_supplied_pid(daemon_setup):
    build, _, _, _, _ = daemon_setup
    signals = []
    daemon, _, calls = build(send_signal=lambda pid, sig: signals.append((pid, sig)))
    assert daemon.restart(42, pytest.fail) == RestartInitiated(42)
    assert signals == [(42, signal.SIGTERM)]
    assert calls == []


def test_restart_signal_failure_names_the_process_and_log(daemon_setup):
    build, _, _, log, _ = daemon_setup

    def fail(pid, sig):
        raise ProcessLookupError("process gone")

    daemon, _, _ = build(send_signal=fail)
    with pytest.raises(SystemExit, match="PID 42: process gone") as failure:
        daemon.restart(42, pytest.fail)
    assert str(log) in str(failure.value)
