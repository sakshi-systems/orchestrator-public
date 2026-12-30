"""Configured hook execution and reporting."""

from __future__ import annotations

import asyncio
import json
from collections import deque
from typing import cast

import pytest

from foundation.outside_call import OutsideResult
from sakshi import alerts
from sakshi.hook_runner import HookRunner
from sakshi.sakshi_settings import HookEntry, HookEvent, PARENT_SESSION_NAMES

STOP = HookEvent.STOP
OK = OutsideResult(0, b"", b"")
FAILED = OutsideResult(2, b"discard this", b"first line\nsecond line")


class Calls:
    def __init__(self, *responses):
        self.responses = deque(responses)
        self.calls = []
        self.now = 0.0

    async def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        elapsed, result = self.responses.popleft()
        self.now += elapsed
        if isinstance(result, BaseException):
            raise result
        return result


def folder_of(repo, number=1):
    return repo / ".ai-factory" / "architects" / "owner" / str(number)


def runner_for(repo, entries, calls, reports, *, listed=None):
    """A runner over ``entries`` as they stand at each run, or over what
    ``listed`` gives."""

    async def present():
        return list(entries)

    return HookRunner(
        entries=listed or present, call=calls,
        parent_environment={**dict.fromkeys(PARENT_SESSION_NAMES, "parent"),
                            "PATH": "/bin", "SAKSHI_HEAD": "old",
                            "SAKSHI_STATE_DIR": "old"},
        state_dir=repo / "state", report_failure=reports.append,
        clock=lambda: calls.now)


def test_matching_scripts_share_payload_environment_and_elapsed_budget(tmp_path):
    folder = folder_of(tmp_path)
    folder.mkdir(parents=True)
    (folder.parent / "team.json").write_text(
        '{"heads":[{"folder":"1","roles":["builder","architect"]}]}',
        encoding="utf-8")
    calls = Calls(
        (2, OutsideResult(0, b"\r\nfirst \xff\n", b"")),
        (3, FAILED),
        (0, OutsideResult(0, b"\nsecond\n", b"")),
        (5, TimeoutError("at the bound")),
    )
    reports = []
    entries = [
        HookEntry(STOP, "first\ncommand"),
        HookEntry(cast(HookEvent, "SessionStart"), "other event"),
        *(HookEntry(STOP, command) for command in ("fail", "second", "slow", "late")),
    ]
    runner = runner_for(tmp_path, entries, calls, reports)
    assert asyncio.run(runner.run(
        STOP, str(folder), "session", context_used=42, context_size=100
    )) == "first �\n\nsecond"
    assert reports == []
    assert [argv for argv, _ in calls.calls] == [
        ["/bin/sh", "-c", command]
        for command in ("first\ncommand", "fail", "second", "slow")
    ]
    assert [options["bound"] for _, options in calls.calls] == [10, 8, 5, 5]
    expected = {
        "hook_event_name": "Stop", "session_id": "session", "cwd": str(tmp_path),
        "folder": str(folder), "roles": ["builder", "architect"],
        "context_used": 42, "context_size": 100,
    }
    payload = calls.calls[0][1]["stdin"]
    for _, options in calls.calls:
        assert options["stdin"] is payload
        assert json.loads(payload) == expected
        assert options["cwd"] == tmp_path
        assert options["environment"] == {
            "PATH": "/bin", "SAKSHI_HEAD": str(folder),
            "SAKSHI_STATE_DIR": str(tmp_path / "state"),
        }


def test_a_hands_script_is_handed_no_roles(tmp_path):
    head = folder_of(tmp_path)
    head.mkdir(parents=True)
    (head.parent / "team.json").write_text(
        '{"heads":[{"folder":"1","roles":["builder"]}]}', encoding="utf-8")
    hand = head / "editor"
    calls = Calls((0, OK))
    runner = runner_for(tmp_path, [HookEntry(STOP, "one")], calls, [])

    asyncio.run(runner.run(STOP, str(hand), "session"))

    payload = json.loads(calls.calls[0][1]["stdin"])
    assert payload["roles"] == []
    assert payload["folder"] == str(hand)


def test_each_entry_has_its_own_failure_row_across_heads(tmp_path, capsys):
    reports = []
    # Each entry has a row of its own. The second stays successful.
    first_row = [FAILED, OSError("could not start"), TimeoutError("bound"),
                 FAILED, OK, FAILED, FAILED, FAILED]
    responses = []
    for result in first_row:
        if isinstance(result, TimeoutError):
            responses.append((10, result))
        else:
            responses.extend(((0, result), (0, OK)))
    calls = Calls(*responses)
    runner = runner_for(
        tmp_path, [HookEntry(STOP, "repeat"), HookEntry(STOP, "other")],
        calls, reports)

    async def run():
        for index in range(len(first_row)):
            folder = folder_of(tmp_path, 1 + index % 2)
            assert await runner.run(STOP, str(folder), "id") is None
            assert len(reports) == (0 if index < 2 else 1 if index < 7 else 2)

    asyncio.run(run())
    assert reports == ["repeat", "repeat"]
    assert json.loads(calls.calls[0][1]["stdin"])["roles"] == []
    logs = capsys.readouterr().err.splitlines()
    assert len(logs) == 4
    assert "Stop" in logs[0] and str(folder_of(tmp_path)) in logs[0]
    assert "first line\\nsecond line" in logs[0]
    assert "bound" in logs[1]


def test_cancellation_leaves_the_failure_row_intact(tmp_path):
    reports = []
    calls = Calls(*[(0, result) for result in
                    (FAILED, FAILED, asyncio.CancelledError(), FAILED)])
    runner = runner_for(tmp_path, [HookEntry(STOP, "one")], calls, reports)
    folder = str(folder_of(tmp_path))

    async def run():
        await runner.run(STOP, folder, "id")
        await runner.run(STOP, folder, "id")
        with pytest.raises(asyncio.CancelledError):
            await runner.run(STOP, folder, "id")
        assert reports == []
        await runner.run(STOP, folder, "id")

    asyncio.run(run())
    assert reports == ["one"]


def test_a_changed_list_acts_at_the_next_run(tmp_path):
    calls = Calls((0, OK), (0, OK), (0, OK))
    entries = [HookEntry(STOP, "one")]
    runner = runner_for(tmp_path, entries, calls, [])
    folder = str(folder_of(tmp_path))
    prompt = HookEvent.USER_PROMPT_SUBMIT

    async def run():
        await runner.run(prompt, folder, "id")
        await runner.run(STOP, folder, "id")
        entries[:] = [HookEntry(STOP, "two"), HookEntry(prompt, "words")]
        await runner.run(STOP, folder, "id")
        await runner.run(prompt, folder, "id")

    asyncio.run(run())
    assert [argv[-1] for argv, _ in calls.calls] == ["one", "two", "words"]


def test_a_kept_entry_keeps_its_count_over_a_reading(tmp_path):
    calls = Calls((0, FAILED), (0, FAILED), (0, OK), (0, FAILED))
    reports = []
    entries = [HookEntry(STOP, "one")]
    runner = runner_for(tmp_path, entries, calls, reports)
    folder = str(folder_of(tmp_path))

    async def run():
        await runner.run(STOP, folder, "id")
        await runner.run(STOP, folder, "id")
        entries.insert(0, HookEntry(STOP, "added"))
        assert reports == []
        await runner.run(STOP, folder, "id")

    asyncio.run(run())
    assert reports == ["one"]


def test_a_dropped_entry_starts_its_count_anew(tmp_path):
    calls = Calls((0, FAILED), (0, FAILED), (0, FAILED))
    reports = []
    entry = HookEntry(STOP, "one")
    entries = [entry]
    runner = runner_for(tmp_path, entries, calls, reports)
    folder = str(folder_of(tmp_path))

    async def run():
        await runner.run(STOP, folder, "id")
        await runner.run(STOP, folder, "id")
        entries.clear()
        await runner.run(STOP, folder, "id")
        entries.append(entry)
        await runner.run(STOP, folder, "id")

    asyncio.run(run())
    assert len(calls.calls) == 3
    assert reports == []


def test_the_list_is_asked_for_before_the_scripts_time_begins(tmp_path):
    calls = Calls((2, OK), (0, OK))

    async def listed():
        calls.now += 4
        return [HookEntry(STOP, "first"), HookEntry(STOP, "second")]

    runner = runner_for(tmp_path, [], calls, [], listed=listed)

    asyncio.run(runner.run(STOP, str(folder_of(tmp_path)), "id"))

    assert [options["bound"] for _, options in calls.calls] == [10, 8]


def test_script_failure_alert_has_fixed_lines(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(alerts, "notify", lambda *args: sent.append(args))
    settings = object()
    alerts.report_script_failure(settings, tmp_path / "sakshi.log", "echo 'notice'")
    assert sent == [(
        settings,
        "Script failing: echo 'notice'\n"
        "Reason: it failed three times running, and the log says how: "
        f"{tmp_path}/sakshi.log",
        "stop",
    )]
