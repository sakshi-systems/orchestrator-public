"""The values of the service that starts Sakshi with a person's machine: the
file's place and text and the two calls of `launchctl`. Every expected value is
written out here."""

import plistlib
from pathlib import Path

from sakshi.login_service import (
    bootout,
    bootstrap,
    service_file,
    service_text,
)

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
