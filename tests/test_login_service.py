"""The login agent's plist, launchctl commands and observation results."""

import plistlib
import subprocess
from pathlib import Path

import pytest

from sakshi.login_service import (
    LoginService,
    bootout,
    bootstrap,
    service_file,
    service_text,
)
from sakshi.service import ObservationFailure, ServiceObservation

FILE = Path("/a home/Library/LaunchAgents/sakshi-systems.sakshi.plist")


def test_the_service_lies_among_the_login_agents_of_the_home() -> None:
    assert service_file(Path("/a home")) == FILE


def test_the_text_holds_the_whole_service() -> None:
    text = service_text("/tools & more/sakshi", "/tools & more:/usr/bin",
                        Path("/state/sakshi.log"))

    assert plistlib.loads(text.encode("utf-8")) == {
        "Label": "sakshi-systems.sakshi",
        "ProgramArguments": ["/tools & more/sakshi", "--service"],
        "EnvironmentVariables": {"PATH": "/tools & more:/usr/bin"},
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ExitTimeOut": 60,
        "StandardOutPath": "/state/sakshi.log",
        "StandardErrorPath": "/state/sakshi.log",
    }


def test_the_calls_name_the_users_login_domain() -> None:
    assert bootout(501) == [
        "launchctl", "bootout", "gui/501/sakshi-systems.sakshi"]
    assert bootstrap(501, FILE) == [
        "launchctl", "bootstrap", "gui/501",
        "/a home/Library/LaunchAgents/sakshi-systems.sakshi.plist"]


TARGET = "gui/501/sakshi-systems.sakshi"


def job(body: str) -> str:
    return f"{TARGET} = {{\n{body}\n}}\n"


def test_the_login_observation_reads_the_xpcproxy_pid() -> None:
    def run(argv, *, timeout=None):
        assert argv == ["launchctl", "print", TARGET]
        assert timeout == 2.5
        return 0, job("\tstate = xpcproxy\n\tpid = 89118")

    service = LoginService(Path("/a home"), 501, Path("/state/sakshi.log"),
                           run, lambda _: None)

    assert service.observe(timeout=2.5) == ServiceObservation(True, 89118)


def test_the_login_observation_reads_the_first_level_pid_after_lwcr() -> None:
    output = job(
        "\tLWCR = {\n\t\tlaunch constraints => {\n"
        "\t\t\tpid = 17\n\t\t}\n\t}\n\tpid = 89118"
    )
    service = LoginService(Path("/a home"), 501, Path("/state/sakshi.log"),
                           lambda argv: (0, output), lambda _: None)

    assert service.observe() == ServiceObservation(True, 89118)


@pytest.mark.parametrize("body", [
    "\tstate = running\n\tproperties = {\n\t\tpid = 17\n\t}",
    "\tstate = running",
    " pid = 17",
    "\tpid = 0",
    "\tpid = +17",
    "\tpid = 17 extra",
    "\tpid = 17 ",
    "\tpid = ١٧",
])
def test_a_registered_login_job_can_have_no_first_level_pid(body) -> None:
    service = LoginService(Path("/a home"), 501, Path("/state/sakshi.log"),
                           lambda argv: (0, job(body)), lambda _: None)

    assert service.observe() == ServiceObservation(registered=True)


@pytest.mark.parametrize("output", ["", "Unrelated launchctl output"])
def test_status_113_means_the_login_job_is_absent(output) -> None:
    service = LoginService(Path("/a home"), 501, Path("/state/sakshi.log"),
                           lambda argv: (113, output), lambda _: None)

    assert service.observe() == ServiceObservation(registered=False)


@pytest.mark.parametrize("status, output", [
    (112, "Could not find domain for user gui: 501"),
    (125, "Domain does not support specified action"),
    (42, job("\tstate = running\n\tpid = 1")),
])
def test_an_unusable_login_observation_carries_a_diagnostic(status, output) -> None:
    service = LoginService(Path("/a home"), 501, Path("/state/sakshi.log"),
                           lambda argv: (status, output), lambda _: None)

    answer = service.observe()

    assert isinstance(answer, ObservationFailure)
    assert answer.diagnostic == (
        f"launchctl print {TARGET} ended with {status}\n{output.rstrip()}"
    )


def test_a_timed_out_login_observation_carries_a_diagnostic() -> None:
    def run(argv, *, timeout=None):
        raise subprocess.TimeoutExpired(argv, timeout)

    service = LoginService(Path("/a home"), 501, Path("/state/sakshi.log"),
                           run, lambda _: None)

    answer = service.observe(timeout=0.5)

    assert isinstance(answer, ObservationFailure)
    assert f"launchctl print {TARGET} timed out" in answer.diagnostic
