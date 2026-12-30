"""The settings file read anew while Sakshi lives: the list it holds now, the
last good one where it cannot be used, and a fault told once.  What a hand runs
on is what the file says now, and a fault met in reading it is raised and left
for the list's next call to tell."""

from __future__ import annotations

import asyncio
import json
import threading

import pytest

from sakshi import alerts
from sakshi.live_settings import LiveSettings
from sakshi.sakshi_settings import (
    HandSettings,
    HookEntry,
    HookEvent,
    SettingsUnusable,
)

from tests.held_fakes import soon, until

RUNTIMES = ("claude",)
START = [HookEntry(HookEvent.STOP, "start")]


def write_hooks(path, command):
    path.write_text(json.dumps({"hooks": [
        {"event": "Stop", "command": command},
    ]}), encoding="utf-8")


def listed(command):
    return [HookEntry(HookEvent.STOP, command)]


def settings_of(path, reports):
    return LiveSettings(path, RUNTIMES, START,
                        lambda: reports.append("told"))


def test_a_list_changed_in_the_file_is_given_at_the_next_call(tmp_path):
    path = tmp_path / "sakshi.json"
    reports = []
    live = settings_of(path, reports)

    async def run():
        write_hooks(path, "one")
        assert await live.hooks() == listed("one")
        write_hooks(path, "two")
        assert await live.hooks() == listed("two")

    asyncio.run(run())
    assert reports == []


def test_an_unusable_file_keeps_the_starts_list_and_is_told_once(
        tmp_path, capsys):
    path = tmp_path / "sakshi.json"
    path.write_text("{", encoding="utf-8")
    reports = []
    live = settings_of(path, reports)

    async def run():
        assert await live.hooks() == START
        assert await live.hooks() == START

    asyncio.run(run())
    assert reports == ["told"]
    # The loader's message has two lines here, and the log gets one.
    [line] = capsys.readouterr().err.splitlines()
    assert str(path) in line


def test_an_unusable_file_keeps_the_list_read_last(tmp_path):
    path = tmp_path / "sakshi.json"
    reports = []
    live = settings_of(path, reports)

    async def run():
        write_hooks(path, "read")
        assert await live.hooks() == listed("read")
        path.write_text("[]", encoding="utf-8")
        assert await live.hooks() == listed("read")

    asyncio.run(run())
    assert reports == ["told"]


def test_another_fault_is_told_anew(tmp_path, capsys):
    path = tmp_path / "sakshi.json"
    reports = []
    live = settings_of(path, reports)

    async def run():
        path.write_text('{"first": 1}', encoding="utf-8")
        await live.hooks()
        path.write_text('{"second": 1}', encoding="utf-8")
        await live.hooks()

    asyncio.run(run())
    assert reports == ["told", "told"]
    assert len(capsys.readouterr().err.splitlines()) == 2


def test_the_same_fault_after_a_good_reading_is_told_anew(tmp_path):
    path = tmp_path / "sakshi.json"
    reports = []
    live = settings_of(path, reports)

    async def run():
        path.write_text("[]", encoding="utf-8")
        await live.hooks()
        write_hooks(path, "mended")
        await live.hooks()
        path.write_text("[]", encoding="utf-8")
        assert await live.hooks() == listed("mended")

    asyncio.run(run())
    assert reports == ["told", "told"]


def test_two_calls_that_meet_tell_once(tmp_path):
    path = tmp_path / "sakshi.json"
    path.write_text("[]", encoding="utf-8")
    reports = []
    release = threading.Event()

    def report():
        reports.append("told")
        release.wait()

    live = LiveSettings(path, RUNTIMES, START, report)

    async def run():
        try:
            first = asyncio.create_task(live.hooks())
            await until(lambda: reports)
            assert await soon(live.hooks()) == START
            assert reports == ["told"]
            write_hooks(path, "mended")
            assert await soon(live.hooks()) == listed("mended")
            release.set()
            assert await soon(first) == listed("mended")
        finally:
            release.set()

    asyncio.run(run())
    assert reports == ["told"]


def test_the_hand_is_what_the_file_says_now(tmp_path):
    path = tmp_path / "sakshi.json"
    live = settings_of(path, [])

    def write_hand(model):
        path.write_text(json.dumps({"hand": {
            "runtime": "claude", "model": model, "effort": "low",
        }}), encoding="utf-8")

    write_hand("one")
    assert live.hand() == HandSettings("claude", "one", "low")
    write_hand("two")
    assert live.hand() == HandSettings("claude", "two", "low")
    path.write_text("{}", encoding="utf-8")
    assert live.hand() is None


def test_a_failed_reading_of_the_hand_leaves_the_fault_to_be_told(
        tmp_path, capsys):
    path = tmp_path / "sakshi.json"
    path.write_text("[]", encoding="utf-8")
    reports = []
    live = settings_of(path, reports)

    with pytest.raises(SettingsUnusable):
        live.hand()
    assert reports == []
    assert capsys.readouterr() == ("", "")

    assert asyncio.run(live.hooks()) == START
    assert reports == ["told"]
    [line] = capsys.readouterr().err.splitlines()
    assert str(path) in line


def test_the_alert_of_an_unusable_file_has_fixed_lines(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "notify", lambda *args: sent.append(args))
    settings = object()
    alerts.report_settings_not_read(
        settings, tmp_path / "sakshi.json", tmp_path / "sakshi.log")
    assert sent == [(
        settings,
        f"Settings not read: {tmp_path}/sakshi.json\n"
        "Reason: the last good list of hooks stays in force, and the log says "
        f"why: {tmp_path}/sakshi.log",
        "stop",
    )]
