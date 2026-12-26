"""The Linux user service definition and its systemd commands."""

import subprocess
from pwd import struct_passwd

import pytest

from sakshi.service import KeeperAct, ObservationFailure, RestartInitiated, ServiceObservation
from sakshi.systemd_service import SystemdService


SHOW = ["systemctl", "--user", "show", "sakshi.service",
        "--property=LoadState", "--property=MainPID"]
LINGER = ["loginctl", "show-user", "501", "--property=Linger"]
RELOAD = ["systemctl", "--user", "daemon-reload"]
DISABLE = ["systemctl", "--user", "disable", "--now", "sakshi.service"]
RESTART = ["systemctl", "--user", "restart", "sakshi.service"]
LOADED = "LoadState=loaded\nMainPID=0\n"
BUS_ERROR = "Failed to connect to bus: No such file or directory"


@pytest.fixture
def service_for(tmp_path):
    home = tmp_path / 'account "with space" 5%'
    log = home / ".local/state/sakshi/sakshi.log"
    account = struct_passwd(("person", "", 501, 20, "", str(home), "/bin/sh"))

    def make(*answers, living=False):
        calls = []
        responses = iter(answers)

        def run(argv, *, timeout=None):
            calls.append((argv, timeout))
            answer = next(responses)
            if isinstance(answer, subprocess.TimeoutExpired):
                raise answer
            return answer

        return SystemdService(account, log, run, lambda: living), calls

    return make, home, log


def test_unit_text(service_for):
    make, home, _ = service_for
    service, _ = make()
    assert service.path == home / ".config/systemd/user/sakshi.service"
    log = home.parent / 'account "with space" 5%%/.local/state/sakshi/sakshi.log'
    assert service.prepare(r'/bin/a "quote"\5%/sakshi', r'/bin/a "quote"\5%:/bin') == (
        "[Service]\n"
        r'ExecStart="/bin/a \"quote\"\\5%%/sakshi" --service' "\n"
        r'Environment="PATH=/bin/a \"quote\"\\5%%:/bin"' "\n"
        "Restart=on-failure\n"
        "RestartSec=10\n"
        "TimeoutStopSec=60\n"
        "KillMode=process\n"
        f"StandardOutput=append:{log}\n"
        f"StandardError=append:{log}\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


@pytest.mark.parametrize("output, expected", [
    ("LoadState=loaded\nMainPID=42\n", ServiceObservation(True, 42)),
    (LOADED, ServiceObservation(True)),
    ("MainPID=0\nLoadState=not-found\n", ServiceObservation(False)),
])
def test_observe_reports_registration_and_pid(service_for, output, expected):
    make, _, _ = service_for
    service, calls = make((0, output))
    assert service.observe(timeout=2.5) == expected
    assert calls == [(SHOW, 2.5)]


@pytest.mark.parametrize("answer, detail", [
    ((1, BUS_ERROR), BUS_ERROR),
    ((0, "LoadState=loaded"), "Unreadable MainPID"),
    ((0, "MainPID=abc"), "MainPID=abc"),
    ((0, "MainPID=-1"), "MainPID=-1"),
    (subprocess.TimeoutExpired(SHOW, 2.5), "timed out"),
    (subprocess.TimeoutExpired(SHOW, 2.5, output=b"Waiting for the user manager\n"),
     "Waiting for the user manager"),
])
def test_observe_preserves_failed_command_diagnostic(service_for, answer, detail):
    make, _, _ = service_for
    service, calls = make(answer)
    result = service.observe(timeout=2.5)
    assert isinstance(result, ObservationFailure)
    assert " ".join(SHOW) in result.diagnostic
    assert detail in result.diagnostic
    assert calls == [(SHOW, 2.5)]


def test_lay_compares_the_unit_when_the_manager_answers(service_for):
    make, _, _ = service_for
    service, calls = make(*[(0, LOADED)] * 3)
    assert service.lay("first\n") == "laid"
    assert service.lay("first\n") == "stood"
    assert service.lay("second\n") == "corrected"
    assert service.path.read_bytes() == b"second\n"
    assert calls == [(SHOW, None)] * 3


def test_lay_refuses_a_hand_started_sakshi_before_writing(service_for):
    make, _, _ = service_for
    service, calls = make((0, LOADED), living=True)
    with pytest.raises(SystemExit, match="started by hand"):
        service.lay("definition\n")
    assert not service.path.exists()
    assert calls == [(SHOW, None)]


@pytest.mark.parametrize("linger_answer", [(0, "Linger=no\n"), (1, "No such user")])
def test_lay_gives_the_keeper_act_when_the_manager_is_unavailable(
        service_for, linger_answer):
    make, _, _ = service_for
    service, calls = make((1, BUS_ERROR), linger_answer)
    result = service.lay("definition\n")
    assert isinstance(result, KeeperAct)
    assert result.path == service.path
    assert result.commands == ("sudo loginctl enable-linger person",)
    assert f"{' '.join(SHOW)} ended with 1\n{BUS_ERROR}" in result.reason
    assert "Run sakshi setup again after the keeper enables lingering" in result.reason
    assert service.path.read_bytes() == b"definition\n"
    assert calls == [(SHOW, None), (LINGER, None)]


def test_lay_reports_an_unavailable_manager_for_a_lingering_user(service_for):
    make, _, _ = service_for
    service, calls = make((1, BUS_ERROR), (0, "Linger=yes\n"))
    with pytest.raises(SystemExit) as failed:
        service.lay("definition\n")
    assert str(failed.value) == f"{' '.join(SHOW)} ended with 1\n{BUS_ERROR}"
    assert service.path.read_bytes() == b"definition\n"
    assert calls == [(SHOW, None), (LINGER, None)]


@pytest.mark.parametrize("living", [False, True])
@pytest.mark.parametrize("lingering", [False, True])
def test_start_reloads_and_enables(service_for, capsys, living, lingering):
    make, _, _ = service_for
    linger = "yes" if lingering else "no"
    service, calls = make((0, ""), (0, ""), (0, f"Linger={linger}\n"))
    service.start(living=living)
    enable = ["systemctl", "--user", "enable"]
    if not living:
        enable.append("--now")
    enable.append("sakshi.service")
    assert calls == [(RELOAD, None), (enable, None), (LINGER, None)]
    lines = capsys.readouterr().out.splitlines()
    if lingering:
        assert lines == []
    else:
        [line] = lines
        assert "last logout" in line
        assert "sudo loginctl enable-linger person" in line


def test_restart_supplies_the_prior_pid_to_the_common_wait(service_for):
    make, _, _ = service_for
    service, calls = make((0, ""))
    assert service.restart(
        42, lambda: pytest.fail("systemd owns the stop and start")
    ) == RestartInitiated(42)
    assert calls == [(RESTART, None)]


def test_restart_reports_command_status_output_and_log(service_for):
    make, _, log = service_for
    service, calls = make((5, "Job failed"))
    with pytest.raises(SystemExit) as failed:
        service.restart(42, lambda: pytest.fail("systemd owns the stop and start"))
    assert str(failed.value) == (
        f"{' '.join(RESTART)} ended with 5\nJob failed\nSakshi's log is {log}")
    assert calls == [(RESTART, None)]


def test_remove_disables_the_unit_and_reloads(service_for):
    make, _, _ = service_for
    service, calls = make((0, ""), (0, ""))
    assert service.remove() == "not there"
    assert calls == []
    service.path.parent.mkdir(parents=True)
    service.path.write_text("definition\n")
    assert service.remove() == "taken away"
    assert not service.path.exists()
    assert calls == [(DISABLE, None), (RELOAD, None)]


def test_failed_disable_keeps_the_unit(service_for):
    make, _, _ = service_for
    service, calls = make((1, BUS_ERROR))
    service.path.parent.mkdir(parents=True)
    service.path.write_text("definition\n")
    with pytest.raises(SystemExit) as failed:
        service.remove()
    assert str(failed.value) == f"{' '.join(DISABLE)} ended with 1\n{BUS_ERROR}"
    assert service.path.read_bytes() == b"definition\n"
    assert calls == [(DISABLE, None)]
