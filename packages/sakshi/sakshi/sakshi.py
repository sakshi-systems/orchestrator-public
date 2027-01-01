"""Sakshi, the always-running process: it starts, claims the machine
once, holds the heads of its list, loading at its start those it owes a start
and those whose runtime is loaded at the start, and every other at its first
need, serves the review door, the heads' door and the window's door, runs the
reviews it accepts, looks at the letters that wait for heads with no agent,
looks at the tickets of the projects its settings list, and keeps the token of
the GitHub App where one is named.  Its commands send the running process a
review request, a hold, a release, a letter from one head to another or from an
orchestrator run to a head and the question whether a head is held, and `window`
joins its standard streams to it; `team` reads a repository's heads without
it.  `hook` answers the provider's hook: at a session's start it prints the
head's line, without the running process, and before a letter it asks the
running process that the addressee stand, letting the letter go where none
runs.  `git-credential` gives git the App's token of the owner in the
repository's path, without the running process.  `setup` lays what Sakshi
needs of a person's machine, the service that starts him with it among it,
starts him anew by that service, and takes away what it laid, and needs no
running process.
With `--service`, as a service starts it, a start it refuses ends with 0 and
is reported."""

from __future__ import annotations

import argparse
import asyncio
import errno
import fcntl
import os
import pwd
import resource
import signal
import stat
import sys
import time
import uuid
from collections.abc import Callable, Mapping
from functools import partial
from pathlib import Path
from typing import Protocol

from foundation.outside_call import call_outside

from .acp_session import AcpOpener
from .agent_session import PAGE_BOUNDS, ContextFill
from .alerts import (
    report_head_not_compacted,
    report_head_not_held,
    report_letters_not_read,
    report_review_failure,
    report_script_failure,
    report_settings_not_read,
    report_start_refused,
    report_ticket_not_started,
    report_ticket_stopped,
    report_tickets_not_looked_at,
    report_token_not_renewed,
)
from .buffer_script import run as run_buffer_script
from .claude_head import ClaudeHeadRuntime
from .claude_runtime import ClaudeRuntime
from .codex_queue import CodexQueue, codex_home
from .codex_runtime import CodexRuntime
from .compaction_script import run as run_compaction_script
from .failures import say, words_of
from .gh_sign_in import GhSignIn, hosts_file
from .git_credential import GitCredentialError, answer_to
from .head_address import LocatorFault, write_address
from .head_letter import tell_command
from .held_heads import HeldHeads
from .held_list import LIST_NAME, HeldList
from .held_runtime import HeldRuntimeProtocol
from .heads_door import (
    HeadsAnswer,
    HeadsDoorUnavailable,
    HeadsRefusal,
    ask_heads,
    serve_heads,
)
from .hermes_runtime import HermesRuntime
from .hook_runner import HookRunner
from .letter_hook import refusal_of
from .letter_look import LetterLook
from .live_settings import LiveSettings
from .login_service import LoginService
from .machine_setup import Machine, run_command, set_up, start_anew, take_away
from .moments import read_process, read_session_start, session_start_line, session_start_text
from .retrospective_script import run as run_retrospective_script
from .review_door import ReviewDoorUnavailable, ask, serve
from .review_intake import AcceptedReview, ReviewIntake
from .review_run import ReviewRun
from .review_workspace import ReviewWorkspaces
from .sakshi_settings import (
    SETTINGS_NAME,
    GitHubAppSettings,
    HookEntry,
    HookEvent,
    load_sakshi_settings,
)
from .seeds import SeedFault, lay_seeds
from .service import ServiceProtocol
from .start_script import run as run_start_script
from .system_daemon import SystemDaemon, daemon_file
from .systemd_service import SystemdService
from .team_heads import TeamHead, heads_of
from .team_record import TeamRecordFault
from .tickets import TicketLook
from .token_renewal import AppProtocol, TokenRenewal
from .user_words_script import run as run_user_words_script
from .waiting import wait_out
from .window import WINDOW_SOCKET_NAME, serve_window
from .window_pipe import WindowUnavailable, join_window

LOCK_NAME = "sakshi.lock"
LOG_NAME = "sakshi.log"
DAEMON_DIRECTORY = Path("/Library/LaunchDaemons")
#: The soft limit of open files Sakshi raises himself to.
OPEN_FILES = 4096
#: The most bytes of UTF-8 the text of a letter may have.
LETTER_BYTES = 32 * 1024

#: The runtimes a held head can have, each name with what makes its
#: implementation from the state directory.
_HELD_RUNTIMES: Mapping[str, Callable[[Path], HeldRuntimeProtocol]] = {
    ClaudeRuntime.name: lambda _directory: ClaudeRuntime(),
    CodexRuntime.name: CodexRuntime,
    HermesRuntime.name: lambda _directory: HermesRuntime(),
}


def _state_dir(given: str | None, *, home: Path | None = None) -> Path:
    """The state directory resolved to its absolute path, symlinks included, whatever form
    the argument took; the default is resolved here, never at import time."""
    if given is not None:
        return Path(given).expanduser().resolve()
    return ((Path.home() if home is None else home) / ".local/state/sakshi").resolve()


def _prepare(directory: Path) -> None:
    """Create the state directory readable by its owner only; refuse one that is not.

    A directory that cannot be looked at or made is refused too. An existing directory's mode
    is never changed.
    """
    try:
        if directory.exists():
            mode = stat.S_IMODE(directory.stat().st_mode)
            if mode & 0o077:
                raise SystemExit(
                    f"Sakshi's state directory {directory} is open to the group or to others "
                    f"(mode {mode:04o}); it must be readable by its owner only"
                )
            return
        directory.mkdir(mode=0o700, parents=True)
    except OSError as error:
        raise SystemExit(f"Sakshi cannot use his state directory {directory}: {error}") from None


def _claim(directory: Path) -> int:
    """Hold the non-blocking exclusive flock on sakshi.lock; the lock is the claim, not the file.

    The descriptor is non-inheritable, so a child process started later never keeps the lock
    after Sakshi has ended. The file itself stays on disk when the process ends.
    """
    lock_path = directory / LOCK_NAME
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    except OSError as exc:
        raise SystemExit(f"Sakshi cannot create its lock file {lock_path}: {exc}")
    os.set_inheritable(fd, False)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise SystemExit(f"Sakshi is already running: the lock {lock_path} is held")
    return fd


def _is_living(directory: Path) -> bool:
    """Whether a Sakshi lives on the state directory, asked of his lock.

    It creates nothing, a lock file that is not there meaning that none lives, and keeps
    nothing: a lock it gets is given back at once by the closing of the file.
    """
    lock_path = directory / LOCK_NAME
    try:
        fd = os.open(lock_path, os.O_RDWR | os.O_CLOEXEC)
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise SystemExit(f"Cannot open Sakshi's lock file {lock_path}: {exc}")
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        if exc.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
            return True
        raise SystemExit(f"Cannot probe Sakshi's lock file {lock_path}: {exc}") from None
    finally:
        os.close(fd)
    return False


def _github_app(named: GitHubAppSettings, owner: str) -> AppProtocol:
    """The named App as it stands on ``owner``."""
    # imported here alone: without a named App nothing of Sakshi rests on the
    # libraries this module brings
    from .github_app import GitHubApp

    return GitHubApp(app_id=named.id, key=named.key, owner=owner,
                     now=time.time, transport=None)


class DoorFault(SystemExit):
    """A door ended with an error and Sakshi has stopped, which may mend
    itself."""


class DoorProtocol(Protocol):
    """What _stay asks of every door, whatever its kind."""

    async def serve(self) -> None:
        """Serve the door until it is closed, and return once its last
        connection has ended."""

    def aclose(self) -> None:
        """Take no new connection from now on; the open ones go on."""

    def close_connections(self) -> None:
        """The heads have stopped, so end the connections still open.
        It only tells the door and waits for nothing: what the door
        still has to finish is waited for in serve()."""


async def _stay(directory: Path) -> bool:
    """Load the settings, bind its doors, take up the listed heads, run
    the reviews it accepts, look at the letters that wait for heads with
    no agent, keep the named GitHub App's token, look at
    the listed projects' tickets and stop in order.  Of the listed heads
    the start loads those it owes a start and those whose runtime is
    loaded at the start; every other one waits for its first need.

    The settings are loaded first, so a bad file stops the start with
    the loader's message and the lock released by _run, and the seeds
    are laid before a door is bound. The list of heads is read after
    the seeds, and one that cannot be read stops the start the same
    way, with a message naming it. The runtime, the workspaces and the
    run are built, when a repository is listed, before a door is
    bound — a missing claude stops the start naming it with no socket
    laid — and the review door is bound with no repository listed too,
    its answer then being a refusal. The doors are one list, each with
    the name its message uses, under one rule. The startup line comes
    after the handlers are installed and every door is bound, and the
    loads of the start begin after it, so no head's wait or hang delays
    it. Beside them begins the look at the letters, one for each
    runtime that keeps a queue of them, which waits for no App's token.
    With an App named, the renewal of its token begins
    beside the loads of the start, also with no
    project listed, and the looks at tickets, one for each project
    listed, begin when its first asking has ended, well or not; the
    heads and the doors wait for nothing. With none named nothing of
    the App is made, the looks at tickets begin beside the loads of the
    start and the App's module is not imported, since `sakshi hook`,
    which the provider calls at a session's start, enters through this
    module and must not rest on the App's libraries. Neither the looks, at
    letters or at tickets, nor the
    renewal is waited for while Sakshi stays, so one that ends, by an
    error too, ends nothing of Sakshi's. The stop runs in order on
    every way out — a signal, a listener that ends, a cancellation —
    and a step's failure does not skip the next: the looks and the
    renewal cancelled, the intake and the heads closed to new acts,
    the doors closed to new connections, the reviews, the looks and the
    renewal, the heads, the doors' open connections, the runtime, the
    door tasks awaited last, so an idle connection never holds a
    review's cancellation. The ticket looks are cancelled first,
    so no run is started from the stop on; a run
    already started lives on. A cancellation of Sakshi during the stop
    waits for the stop to end and then surfaces. A review admitted
    before the refusal has begun when it is cut, its own run recording
    the failure and reporting it. A hold the stop ends is answered
    before the heads' door's task ends. A listener that ends with an
    error stops Sakshi by a DoorFault naming its door and the error,
    the first of the list where several did. A clean stop returns
    whether the signal waiter completed before the drain.
    """
    settings = load_sakshi_settings(
        directory / SETTINGS_NAME, _HELD_RUNTIMES.keys())
    await lay_seeds(settings)
    entries = HeldList.read(directory / LIST_NAME, _HELD_RUNTIMES.keys())
    reviews: set[asyncio.Task] = set()
    runs: list[ReviewRun] = []

    def on_accepted(review: AcceptedReview) -> None:
        # only schedule the review: this awaits nothing and raises
        # nothing; the set holds the task until it is done
        if not runs:
            return
        task = asyncio.get_running_loop().create_task(runs[0].run(review))
        reviews.add(task)
        task.add_done_callback(reviews.discard)

    intake = ReviewIntake(settings, directory, on_accepted)
    runtime: ClaudeHeadRuntime | None = None
    if settings.repositories:
        try:
            runtime = ClaudeHeadRuntime(
                environment_names=settings.environment)
        except FileNotFoundError as error:
            raise SystemExit(str(error)) from None
        runs.append(ReviewRun(
            runtime=runtime, intake=intake,
            workspaces=ReviewWorkspaces(settings.workspace_root),
            report_failure=partial(report_review_failure, settings)))
    live_settings = LiveSettings(
        directory / SETTINGS_NAME, _HELD_RUNTIMES.keys(), settings.hooks,
        partial(report_settings_not_read, settings,
                directory / SETTINGS_NAME, directory / LOG_NAME))
    hooks = HookRunner(
        entries=live_settings.hooks, call=call_outside,
        parent_environment=os.environ, state_dir=directory,
        report_failure=partial(report_script_failure, settings,
                               directory / LOG_NAME))

    async def start_scripts(folder: str, session_id: str,
                            source: str) -> str | None:
        return await hooks.run(
            HookEvent.SESSION_START, folder, session_id, source=source)

    async def stop_scripts(folder: str, session_id: str,
                           fill: ContextFill | None) -> str | None:
        fields = {} if fill is None else {
            "context_used": fill.used, "context_size": fill.size,
        }
        return await hooks.run(HookEvent.STOP, folder, session_id, **fields)

    async def prompt_scripts(folder: str, session_id: str, prompt: str) -> None:
        await hooks.run(
            HookEvent.USER_PROMPT_SUBMIT, folder, session_id, prompt=prompt)

    runtime_factories = {
        **_HELD_RUNTIMES,
        CodexRuntime.name: lambda directory: CodexRuntime(
            directory, CodexQueue(codex_home(os.environ, Path.home()))),
        HermesRuntime.name: lambda _directory: HermesRuntime(start_scripts),
    }
    runtimes = {name: make(directory)
                for name, make in runtime_factories.items()}
    held = HeldHeads(
        opener=AcpOpener(PAGE_BOUNDS),
        runtimes=runtimes,
        entries=entries,
        bounds=PAGE_BOUNDS,
        report=partial(report_head_not_held, settings),
        report_not_compacted=partial(report_head_not_compacted, settings),
        write_address=write_address,
        clock=time.monotonic,
        wall_clock=time.time,
        sleep=asyncio.sleep,
        parent_environment={**os.environ, "SAKSHI_STATE_DIR": str(directory)},
        stop_scripts=stop_scripts,
        prompt_scripts=prompt_scripts,
        hand=live_settings.hand)
    doors: list[tuple[str, DoorProtocol]] = [
        ("review", serve(directory, intake)),
        ("heads'", serve_heads(directory, held, _HELD_RUNTIMES.keys())),
        ("window's", serve_window(directory, held)),
    ]
    stopped = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stopped.set)
    door_tasks = [asyncio.ensure_future(door.serve()) for _, door in doors]
    print(f"Sakshi is running. State directory: {directory}")
    signal_wait = asyncio.ensure_future(stopped.wait())
    # The stop cancels the looks, at letters and at tickets, and the token
    # renewal before closing the doors.
    ended_first: list[asyncio.Task] = []

    async def run_every_step() -> Exception | None:
        """The stop in order — the looks, at letters and at tickets, and
        the token renewal
        cancelled, the intake and the heads closed to new acts, the
        doors closed to new connections,
        the reviews, the looks and the renewal waited for, the heads,
        the doors' open connections, the runtime, the door tasks awaited
        last — every step run whatever an earlier one raised, the first
        Exception kept, to be raised after the last step when nothing
        else is on its way out. A look's outside call under way has its
        process group ended, and a request of the renewal under way
        ends, before the stop goes on. The heads' stop ends a hold under
        way, whose answer its door writes before its task ends."""
        error: Exception | None = None

        def keep(step: Exception) -> None:
            nonlocal error
            if error is None:
                error = step

        signal_wait.cancel()
        for task in ended_first:
            task.cancel()
        intake.stop()
        held.close_to_new()
        # a review admitted before the refusal has begun by now: yield
        # once, so its run has taken its first step and its own cancel
        # path records the failure and reports it
        await asyncio.sleep(0)
        for _, door in doors:
            try:
                door.aclose()
            except Exception as step:
                keep(step)
        for task in list(reviews):
            task.cancel()
        try:
            # a look or a renewal that ended by a fault gives its error
            # up here
            await asyncio.gather(*reviews, *ended_first,
                                 return_exceptions=True)
        except Exception as step:
            keep(step)
        try:
            await held.stop()
        except Exception as step:
            keep(step)
        for _, door in doors:
            try:
                door.close_connections()
            except Exception as step:
                keep(step)
        if runtime is not None:
            try:
                await runtime.aclose()
            except Exception as step:
                keep(step)
        try:
            await asyncio.gather(*door_tasks, return_exceptions=True)
        except Exception as step:
            keep(step)
        return error

    async def stop_waited_out() -> Exception | None:
        """The stop as a task of its own, waited out: a cancellation of
        Sakshi that lands during the stop is raised once the stop has
        ended and every step has run."""
        stop_task = asyncio.ensure_future(run_every_step())
        await wait_out(stop_task)
        return stop_task.result()

    async def look_after_the_first_asking(
            look: TicketLook, renewal: TokenRenewal | None) -> None:
        """Run a look, after the first asking for the App's token where
        a renewal stands."""
        if renewal is not None:
            await renewal.first_asking_ended()
        await look.run()

    try:
        held.start()
        for name, held_runtime in runtimes.items():
            letters = held_runtime.letters
            if letters is None:
                continue
            letter_look = LetterLook(
                queue=letters,
                runtime=name,
                heads=held,
                report=partial(report_letters_not_read, settings,
                               letters.name, letters.sent_by),
                interval=PAGE_BOUNDS.idle_look,
                sleep=asyncio.sleep)
            ended_first.append(asyncio.ensure_future(letter_look.run()))
        renewal: TokenRenewal | None = None
        named = settings.github_app
        if named is not None:
            renewal = TokenRenewal(
                app=_github_app(named, named.owner),
                sign_in=GhSignIn(hosts_file(os.environ, Path.home())),
                app_id=named.id,
                report=partial(report_token_not_renewed, settings,
                               directory / LOG_NAME),
                now=time.time,
                sleep=asyncio.sleep)
            ended_first.append(asyncio.ensure_future(renewal.run()))
        for project in settings.tickets:
            look = TicketLook(
                checkout=project.checkout,
                roadmap=project.roadmap,
                records=directory / "tickets",
                call=call_outside,
                fresh_start=lambda: str(uuid.uuid4()),
                report_not_looked_at=partial(
                    report_tickets_not_looked_at, settings,
                    directory / LOG_NAME),
                report_not_started=partial(
                    report_ticket_not_started, settings,
                    directory / LOG_NAME),
                report_stopped=partial(
                    report_ticket_stopped, settings,
                    directory / LOG_NAME),
                sleep=asyncio.sleep,
                parent_environment=os.environ)
            ended_first.append(asyncio.ensure_future(
                look_after_the_first_asking(look, renewal)))
        done, _ = await asyncio.wait({signal_wait, *door_tasks},
                                     return_when=asyncio.FIRST_COMPLETED)
        stopped_by_signal = (signal_wait in done
                             and not signal_wait.cancelled()
                             and signal_wait.exception() is None)
    except BaseException:
        # the stop runs on every way out, waited out; what was raised
        # surfaces once the stop has ended
        await stop_waited_out()
        raise
    step_error = await stop_waited_out()
    listener_error: DoorFault | None = None
    for (name, _), task in zip(doors, door_tasks):
        # a listener that ended with an error stops Sakshi with it,
        # whether or not a signal arrived in the same turn
        if not task.cancelled() and task.exception() is not None:
            listener_error = DoorFault(
                f"The {name} door stopped: {task.exception()}")
            break
    if listener_error is not None:
        # the listener's exit surfaces; a step's error is not reported
        raise listener_error
    if step_error is not None:
        raise step_error
    return stopped_by_signal


def _raise_open_files_limit() -> None:
    """Raise the soft limit of open files to OPEN_FILES where it is lower,
    or to the hard limit where that is below it.

    The hard limit stays as it is, and every child started later inherits
    the raised one.
    """
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft < OPEN_FILES:
        resource.setrlimit(
            resource.RLIMIT_NOFILE, (min(OPEN_FILES, hard), hard))


def _run(directory: Path) -> bool:
    """Return the signal stop result after releasing the lock."""
    fd = _claim(directory)
    try:
        _raise_open_files_limit()
        return asyncio.run(_stay(directory))
    finally:
        os.close(fd)


def _run_for_a_service(directory: Path) -> int:
    """Return the service exit status after a clean stop or a reported refusal.

    A refused start is what a person has to mend, so it is printed, reported and returned
    from, and a service starts nothing after it. A completed signal stop returns 75 so
    that the service starts him again. A fault goes on up. A refusal for the settings
    file itself is not reported, since the alerts' keys lie in it.
    """
    try:
        _prepare(directory)
        return 75 if _run(directory) else 0
    except (SeedFault, DoorFault):
        raise
    except SystemExit as refusal:
        print(refusal, file=sys.stderr)
        try:
            settings = load_sakshi_settings(
                directory / SETTINGS_NAME, _HELD_RUNTIMES.keys())
        except SystemExit:
            return 0
        report_start_refused(settings, directory / LOG_NAME)
        return 0


def _review(args: argparse.Namespace) -> int:
    """Send one review request to the running Sakshi over its socket."""
    directory = _state_dir(args.state_dir)
    fields: dict[str, object] = {
        "repository": args.repository,
        "number": args.number,
        "head_commit": args.head_commit,
        "head_repository": args.head_repository,
    }
    try:
        answer = ask(directory, fields)
    except ReviewDoorUnavailable as e:
        print(e, file=sys.stderr)
        return 4
    if answer.accepted:
        return 0
    print(answer.refusal.value, file=sys.stderr)
    return 1


def _ask_heads(state_dir: str | None, fields: dict[str, object]) -> int:
    """Send one request to the running Sakshi over the heads' socket and
    wait for its outcome, printing the session of an accepted hold and the
    runtime of an accepted ``held``.

    On ``settings-unusable`` the value is followed by what is wrong with the
    settings file of the state directory, read here; a file mended meanwhile
    adds nothing."""
    directory = _state_dir(state_dir)
    try:
        answer = ask_heads(directory, fields)
    except HeadsDoorUnavailable as e:
        print(e, file=sys.stderr)
        return 4
    if answer.refusal is not None:
        print(answer.refusal.value, file=sys.stderr)
        if answer.refusal is HeadsRefusal.SETTINGS_UNUSABLE:
            # The wire carries the value alone, so the fault is read here.
            try:
                load_sakshi_settings(
                    directory / SETTINGS_NAME, _HELD_RUNTIMES.keys())
            except SystemExit as refusal:
                print(refusal, file=sys.stderr)
        return 1
    if answer.session is not None:
        print(answer.session)
    if answer.runtime is not None:
        print(answer.runtime)
    return 0


def _callers_state_dir(given: str | None) -> str | None:
    """The state directory of a command a held head may call: the one given,
    else the one ``SAKSHI_STATE_DIR`` names where it is set and not empty, else
    none, which stands for the default."""
    if given is not None:
        return given
    # A held head has the variable of the Sakshi that holds it.
    return os.environ.get("SAKSHI_STATE_DIR") or None


def _hold(args: argparse.Namespace) -> int:
    """Put a head on the running Sakshi's list, or change it there."""
    # The folder is made absolute by its text alone: resolved through a
    # link it would be another address than the head's.
    fields: dict[str, object] = {
        "command": "hold", "folder": os.path.abspath(args.folder)}
    for name in ("runtime", "model", "effort", "session", "roles"):
        value = getattr(args, name)
        if value is not None:
            fields[name] = value
    if args.new:
        fields["new"] = True
    return _ask_heads(args.state_dir, fields)


def _release(args: argparse.Namespace) -> int:
    """Take a head off the running Sakshi's list."""
    return _ask_heads(args.state_dir, {
        "command": "release", "folder": os.path.abspath(args.folder)})


def _tell(args: argparse.Namespace) -> int:
    """Give a letter to a head on the running Sakshi's list: a head's, its
    writer the head ``SAKSHI_HEAD`` names, or with ``--run`` an orchestrator
    run's, which names no writer."""

    def refuse(words: str) -> int:
        print(f"sakshi tell: {words}", file=sys.stderr)
        return 2

    # The writer is asked about before standard input is read, so a caller who
    # is refused never waits there; its form is the door's to judge.  A run
    # started by a held head inherits the variable, so a run's letter never
    # asks it.
    writer = None
    if not args.run:
        writer = os.environ.get("SAKSHI_HEAD")
        if not writer:
            return refuse(
                "SAKSHI_HEAD names no head, so the letter has no writer")
    # One byte past the bound is enough to tell that it is passed.
    data = (sys.stdin.buffer.read(LETTER_BYTES + 1) if args.text == "-"
            else os.fsencode(args.text))
    if not data:
        return refuse("the text is empty")
    # Before decoding: a read cut at the bound may split a character.
    if len(data) > LETTER_BYTES:
        return refuse(f"the text is over {LETTER_BYTES // 1024} KB")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return refuse("the text is not UTF-8")
    fields: dict[str, object] = {
        "command": "tell", "folder": os.path.abspath(args.folder),
        "text": text}
    if writer is not None:
        fields["from"] = writer
    return _ask_heads(_callers_state_dir(args.state_dir), fields)


def _held(args: argparse.Namespace) -> int:
    """Print the runtime of a head on the running Sakshi's list."""
    return _ask_heads(_callers_state_dir(args.state_dir), {
        "command": "held", "folder": os.path.abspath(args.folder)})


def _window(args: argparse.Namespace) -> int:
    """Join the standard streams to the running Sakshi's window."""
    path = _state_dir(args.state_dir) / WINDOW_SOCKET_NAME
    try:
        join_window(path, sys.stdin.fileno(), sys.stdout.fileno())
    except WindowUnavailable as e:
        print(e, file=sys.stderr)
        return 4
    return 0


def _team_line(repository: Path, head: TeamHead) -> str:
    """One head's line, its parts separated by tabs: the head, its roles,
    where it is and, where its locator is readable, the command that writes to
    it. A head with a faulty locator has what is wrong in place of where it is,
    and no command. The values are as they were read, and the folder in the
    command is the repository's by its text, with no link resolved."""
    if head.roles is None:
        roles = "no role recorded"
    elif isinstance(head.roles, TeamRecordFault):
        roles = "roles unreadable"
    else:
        roles = ", ".join(head.roles)
    line = [f"{head.owner}/{head.number}", roles]
    address = head.address
    if isinstance(address, LocatorFault):
        line.append(str(address))
    else:
        parts = (address.runtime, address.session_name, address.session_id)
        line.append(" ".join(part for part in parts if part is not None))
        folder = (repository / ".ai-factory" / "architects"
                  / head.owner / head.number)
        line.append(tell_command(str(folder)))
    return "\t".join(line)


def _team(args: argparse.Namespace) -> int:
    """Print the heads of a repository, read from its files alone."""
    # made absolute by its text, as a head's folder is
    repository = Path(os.path.abspath(args.repository))
    if not os.path.isdir(repository):
        print(f"Not a directory: {repository}", file=sys.stderr)
        return 1
    try:
        found = heads_of(repository)
    except OSError as e:
        print(f"Cannot list the heads' folder: {e}", file=sys.stderr)
        return 1
    for fault in found.record_faults:
        print(fault, file=sys.stderr)
    for head in found.heads:
        print(_team_line(repository, head))
    return 1 if found.record_faults else 0


def _write_hook_bytes(descriptor: int, data: bytes) -> None:
    remaining = memoryview(data)
    while remaining:
        written = os.write(descriptor, remaining)
        if written == 0:
            raise OSError("stdout accepted no bytes")
        remaining = remaining[written:]


def _hook_state_dir() -> Path | None:
    """The state directory of the hook: the one `SAKSHI_STATE_DIR` names, or the
    default one where the variable is absent. None for an empty or relative
    value and for a directory that cannot be resolved."""
    override = os.environ.get("SAKSHI_STATE_DIR")
    if override is not None and not Path(override).is_absolute():
        return None
    try:
        return _state_dir(override)
    except (Exception, SystemExit):
        return None


def _hook_listed_hand(directory: Path | None, folder: str) -> str | None:
    """The hand of a head on the list in `directory`, or None where there is no
    directory or the list cannot be read."""
    if directory is None:
        return None
    # Caught here: an unreadable list ends by SystemExit, which would otherwise
    # take the whole of the head's line with it.
    try:
        held = HeldList.read(directory / LIST_NAME, _HELD_RUNTIMES.keys())
        return held.listed_hand(folder)
    except (Exception, SystemExit):
        return None


def _letter_hook() -> int:
    """Answer the hook run before a letter is sent: 2 with one sentence on
    standard error where the letter is refused, otherwise 0 and not a word."""

    def stand(name: str) -> HeadsAnswer:
        directory = _hook_state_dir()
        if directory is None:
            raise HeadsDoorUnavailable("no state directory")
        return ask_heads(directory, {"command": "stand", "name": name})

    try:
        asked = sys.stdin.buffer.read().decode("utf-8")
        refusal = refusal_of(asked, stand)
        if refusal is not None:
            print(refusal, file=sys.stderr, flush=True)
            return 2
    except (Exception, SystemExit):
        # A hook that fails would hold up every letter of the user's sessions.
        pass
    return 0


def _hook(args: argparse.Namespace) -> int:
    """Answer the provider's hook of the moment given: before a letter, judge
    its addressee; at a session's start, print the admitted head's line and any
    native SessionStart script text."""
    if args.moment == "letter":
        return _letter_hook()
    try:
        directory = _hook_state_dir()
        listed_hand = partial(_hook_listed_hand, directory)
        line = (session_start_text(os.environ, listed_hand) if args.held
                else session_start_line(
                    os.environ, os.getppid(), read_process, listed_hand))
        if line is None:
            return 0
        descriptor = sys.stdout.fileno()
        # Preserve filesystem bytes in the head's address.
        _write_hook_bytes(descriptor, os.fsencode(line + "\n"))
        native = read_session_start(sys.stdin.buffer)
        if native is None:
            return 0
        session_id, source = native
        if directory is None:
            return 0
        settings = load_sakshi_settings(
            directory / SETTINGS_NAME, _HELD_RUNTIMES.keys())

        async def loaded_hooks() -> list[HookEntry]:
            return settings.hooks

        runner = HookRunner(
            entries=loaded_hooks, call=call_outside,
            parent_environment=os.environ, state_dir=directory,
            report_failure=lambda _command: None)
        text = asyncio.run(runner.run(
            HookEvent.SESSION_START, os.environ["SAKSHI_HEAD"], session_id,
            source=source))
        if text:
            _write_hook_bytes(descriptor, text.encode("utf-8") + b"\n")
    except (Exception, SystemExit):
        # A session starts behind this command, so no fault may give another
        # status.
        pass
    return 0


def _script_buffer(args: argparse.Namespace) -> int:
    return run_buffer_script(sys.stdin, sys.stdout, sys.stderr)


def _script_start(args: argparse.Namespace) -> int:
    return run_start_script(sys.stdin.buffer, sys.stdout, sys.stderr)


def _script_compaction(args: argparse.Namespace) -> int:
    def write_stdout(data: bytes) -> None:
        _write_hook_bytes(sys.stdout.fileno(), data)

    return run_compaction_script(sys.stdin.buffer, write_stdout, sys.stderr)


def _script_retrospective(args: argparse.Namespace) -> int:
    def write_stdout(data: bytes) -> None:
        _write_hook_bytes(sys.stdout.fileno(), data)

    return run_retrospective_script(args.repositories, sys.stdin.buffer, write_stdout, sys.stderr)


def _script_user_words(args: argparse.Namespace) -> int:
    return run_user_words_script(args.folders, sys.stdin.buffer, sys.stderr)


def _git_credential(args: argparse.Namespace) -> int:
    """Answer git's question for a credential, as its credential helper."""
    # No token is kept, so there is none to store or to forget.
    if args.operation != "get":
        return 0

    def app_for(owner: str) -> AppProtocol:
        path = _state_dir(args.state_dir) / SETTINGS_NAME
        named = load_sakshi_settings(path, _HELD_RUNTIMES.keys()).github_app
        if named is None:
            raise GitCredentialError(f"no github_app is named in {path}")
        return _github_app(named, owner)

    # Every fault is caught: a helper that fails with no answer has git ask at
    # the terminal, where a head's session would stand.
    try:
        asked = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        answer = asyncio.run(answer_to(asked, app_for))
    except (SystemExit, Exception) as fault:
        words = str(fault) if isinstance(fault, SystemExit) else words_of(fault)
        say(f"sakshi git-credential: {' '.join(words.split())}")
        answer = "quit=1\n"
    os.write(sys.stdout.fileno(), answer.encode())
    return 0


def _setup(args: argparse.Namespace) -> int:
    """Lay, restart or remove Sakshi's service on macOS or Linux.

    The without-login option is macOS-only.
    """
    linux = sys.platform.startswith("linux")
    if not linux and sys.platform != "darwin":
        raise SystemExit("sakshi setup works on macOS and Linux")
    user = os.getuid()
    if user == 0:
        # What root lays in the person's home would be closed to that person.
        raise SystemExit("Call sakshi setup as yourself, without sudo")
    if linux and args.without_login:
        raise SystemExit("sakshi setup --without-login is macOS-only")
    # A step can take minutes, so each line is written out when it is printed,
    # into a pipe too.
    sys.stdout.reconfigure(line_buffering=True)
    try:
        account = pwd.getpwuid(user)
    except KeyError:
        raise SystemExit(f"Cannot find the account for UID {user}") from None
    home = Path(account.pw_dir)
    directory = _state_dir(None, home=home)
    if not args.remove:
        _prepare(directory)
    log = directory / LOG_NAME
    living = partial(_is_living, directory)
    environment = {**os.environ, "HOME": str(home)}
    if linux:
        environment.setdefault("XDG_RUNTIME_DIR", f"/run/user/{user}")
    run = partial(run_command, env=environment)
    service: ServiceProtocol
    if linux:
        service = SystemdService(account, log, run, living)
    elif args.without_login or os.path.lexists(
        daemon_file(DAEMON_DIRECTORY, account.pw_name)
    ):
        service = SystemDaemon(account, log, run, living, args.without_login,
                               DAEMON_DIRECTORY, os.kill)
    else:
        service = LoginService(home, user, log, run, time.sleep)
    machine = Machine(
        home=home,
        environment=os.environ,
        state=directory,
        log=log,
        living=living,
        runtimes=_HELD_RUNTIMES.keys(),
        run=run,
        service=service,
        monotonic=time.monotonic,
        sleep=time.sleep)
    if args.remove:
        take_away(machine)
    elif args.restart:
        start_anew(machine)
    else:
        set_up(machine)
    return 0


def cli() -> None:
    parser = argparse.ArgumentParser(description="Sakshi, the always-running process")
    parser.add_argument("--state-dir", help="state directory (default: ~/.local/state/sakshi/)")
    parser.add_argument("--service", action="store_true",
                        help="a service starts Sakshi so: a refused start then ends with 0")
    commands = parser.add_subparsers(dest="command")
    review = commands.add_parser(
        "review", help="send a review request to the running Sakshi")
    review.add_argument("repository", help="the repository to review, as owner/name")
    review.add_argument("number", type=int, help="the pull request's number")
    review.add_argument("--head-commit", required=True,
                        help="the head commit of the pull request")
    review.add_argument("--head-repository", required=True,
                        help="the head repository, as owner/name")
    review.add_argument("--state-dir", default=argparse.SUPPRESS)
    hold = commands.add_parser(
        "hold", help="put a head on the running Sakshi's list, or change it")
    hold.add_argument("folder", help="the head's folder, or its hand's")
    hold.add_argument("--runtime", choices=list(_HELD_RUNTIMES),
                      help="the runtime the head's session belongs to")
    hold.add_argument("--model", help="the model the head's session runs under")
    hold.add_argument("--effort", help="the effort the head's session runs under")
    hold.add_argument("--role", action="append", dest="roles", metavar="ROLE",
                      help="a role the head plays, given once for each; those "
                           "given are the whole of its roles")
    session = hold.add_mutually_exclusive_group()
    session.add_argument("--session", metavar="ID", help="load this session")
    session.add_argument("--new", action="store_true", help="begin a new session")
    hold.add_argument("--state-dir", default=argparse.SUPPRESS)
    release = commands.add_parser(
        "release", help="take a head off the running Sakshi's list")
    release.add_argument("folder", help="the head's folder, or its hand's")
    release.add_argument("--state-dir", default=argparse.SUPPRESS)
    tell = commands.add_parser(
        "tell", help="give a letter to a head on the running Sakshi's list")
    tell.add_argument("folder", help="the head's folder, or its hand's")
    tell.add_argument("text", help="the letter's text as one argument, or - for "
                                   "standard input, of at most 32 KB")
    tell.add_argument("--run", action="store_true",
                      help="the letter is an orchestrator run's: SAKSHI_HEAD "
                           "is not asked, and the command ends when the letter "
                           "has been handed to the head's agent")
    tell.add_argument("--state-dir", default=argparse.SUPPRESS,
                      help="state directory (without it SAKSHI_STATE_DIR where "
                           "set, else the default)")
    held = commands.add_parser(
        "held", help="print the runtime of a head on the running Sakshi's "
                     "list, loading nobody")
    held.add_argument("folder", help="the head's folder, or its hand's")
    held.add_argument("--state-dir", default=argparse.SUPPRESS,
                      help="state directory (without it SAKSHI_STATE_DIR where "
                           "set, else the default)")
    window = commands.add_parser(
        "window", help="join standard input and output to the running Sakshi's "
                       "window, for Zed to start")
    window.add_argument("--state-dir", default=argparse.SUPPRESS)
    team = commands.add_parser(
        "team", help="print the heads of a repository, their roles, where they "
                     "are and the command that writes to each")
    team.add_argument("repository", help="the repository's directory")
    hook_description = (
        "Print the head's line and configured SessionStart output for held "
        "sessions, or have the addressee of a letter stand before it is sent")
    hook = commands.add_parser("hook", help=hook_description, description=hook_description)
    hook.add_argument("moment", choices=["session-start", "letter"], help="the moment")
    hook.add_argument("--held", action="store_true",
                      help="of session-start alone: the caller knows the session "
                           "to be held, so no process is asked about")
    script = commands.add_parser("script", help="run a shipped script")
    scripts = script.add_subparsers(dest="script", required=True)
    start = scripts.add_parser("start", help="print a head's start notice")
    start.set_defaults(handler=_script_start)
    buffer = scripts.add_parser("buffer", help="check a head's buffer size")
    buffer.set_defaults(handler=_script_buffer)
    compaction = scripts.add_parser("compaction", help="check a head's context fill")
    compaction.set_defaults(handler=_script_compaction)
    retrospective = scripts.add_parser("retrospective", help="check whether a memory is due for a retrospective")
    retrospective.add_argument("repositories", metavar="repository", nargs="+")
    retrospective.set_defaults(handler=_script_retrospective)
    user_words = scripts.add_parser("user-words", help="record the person's message")
    user_words.add_argument("folders", metavar="folder", nargs="+")
    user_words.set_defaults(handler=_script_user_words)
    git_credential = commands.add_parser(
        "git-credential", help="give git the App's token, as its credential helper")
    git_credential.add_argument("operation", help="the operation git names")
    setup = commands.add_parser(
        "setup", help="lay what Sakshi needs on macOS or Linux and start him")
    act = setup.add_mutually_exclusive_group()
    act.add_argument("--remove", action="store_true",
                     help="take away what setup laid, which ends Sakshi; "
                          "the heads' Hermes profile stays")
    act.add_argument("--restart", action="store_true",
                     help="start Sakshi anew by his service")
    act.add_argument("--without-login", action="store_true",
                     help="set up a system daemon for an account without a login (macOS only)")
    args = parser.parse_args()
    handlers = {"review": _review, "hold": _hold, "release": _release,
                "tell": _tell, "held": _held, "window": _window,
                "team": _team,
                "hook": _hook, "git-credential": _git_credential,
                "setup": _setup}
    handler = handlers.get(args.command, getattr(args, "handler", None))
    if handler is not None:
        raise SystemExit(handler(args))
    # The log of the process that stays is read while it works, so each line
    # is written out when it is printed, into a file or a pipe too.
    sys.stdout.reconfigure(line_buffering=True)
    directory = _state_dir(args.state_dir)
    if args.service:
        raise SystemExit(_run_for_a_service(directory))
    else:
        _prepare(directory)
        _run(directory)


if __name__ == "__main__":
    cli()
