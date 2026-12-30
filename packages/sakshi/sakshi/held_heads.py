"""The heads Sakshi holds: one head for one folder, the first loads of the
listed ones side by side, the requests to hold and to release a head, the
refusal of new acts and the stop of every head.  It answers the heads' door
and the window's.

A head is made when its folder is first asked for and is never dropped, so a
folder never has a second gate.  Each is made with its context cycle, which
listens to what the head says and how full its context is.  A release of a head
takes its hand with it, the listed one and one still opening.

What a hand runs on is read at a ``hold``, only where that is of a head, not of
a hand's own folder, with no hand of it listed.  A settings file that cannot be
used refuses that ``hold`` before a role is written.  Where the settings name
what a hand runs on, such a ``hold`` opens the hand first and then loads the
head.  The hand opens in a task of its own, outside the head's queue, and the
``hold`` admits the head's load once the hand stands.  Holds of one head that
meet share one opening; the one that put the hand tells the head of it.  A hand
that fails to open fails the ``hold``, and no load of the head follows.

A request is refused or admitted with no await between the two, so what one
admission takes the next one sees: a session a ``hold`` was given is its
folder's from the admission until that ``hold``'s load has ended, the hand's
opening before it included, whether or not its command still waits. The roles a
``hold`` was given are written to the team's record within that same stretch,
before its load begins, and the load is handed the head's sentence: an agent
that stays is told it only where the roles differ from what was recorded or
the ``hold`` put the hand, and a session the load opens is told it where no
start is owed.

Nothing of the client library, of Sakshi's root, of the alerts or of an engine
is imported.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Awaitable, Callable, Coroutine, Mapping
from dataclasses import dataclass

from foundation.locator import (
    FolderFormFault,
    HeadAddress,
    HeadIdentity,
    hand_folder,
    identity_of_folder,
)

from .agent_opener import AgentOpenerProtocol
from .agent_session import (
    AgentFailure,
    HeldBounds,
    HoldReason,
    TurnEnd,
    TurnFailed,
    TurnLost,
)
from .context_cycle import ContextCycle
from .heads_door import (
    HeadsAnswer,
    HeadsRefusal,
    HeadsRequest,
    HeadsUnanswered,
)
from .held_head import (
    ClosedBy,
    GateClosed,
    HeldHead,
    HeldWish,
    NotHeld,
    PromptScriptsProtocol,
    StopScriptsProtocol,
    WishLacks,
    WishRefused,
    lacking,
)
from .held_list import HeldList
from .held_runtime import HeldRuntimeProtocol
from .sakshi_settings import HandSettings, SettingsUnusable
from .session_record import RecordReader
from .team_record import (
    TeamRecordFault,
    head_sentence,
    head_title,
    write_roles,
)
from .window import HeadRefusal, HeadRefused, WindowHead


#: The refusal of each thing a wish can lack.
_LACKING = {
    WishLacks.RUNTIME_MODEL_AND_EFFORT:
        HeadsRefusal.RUNTIME_MODEL_AND_EFFORT_REQUIRED,
    WishLacks.SESSION: HeadsRefusal.ANOTHER_RUNTIME_NEEDS_A_SESSION,
}


def _wish_of(request: HeadsRequest) -> HeldWish:
    """What a ``hold`` gave and nothing of the entry."""
    return HeldWish(request.runtime, request.model, request.effort,
                    request.session, request.new)


def _tell_failure(folder: str, error: BaseException) -> None:
    """The line of a failed release, by the failure's type alone."""
    print(f"Head {folder}: its release failed ({type(error).__name__})",
          file=sys.stderr, flush=True)


def _tell_unrecorded(folder: str, fault: TeamRecordFault) -> None:
    """The line of roles that were not recorded: the fault's text, its lines
    joined into one."""
    print(f"Head {folder}: its roles were not recorded: "
          f"{' '.join(str(fault).splitlines())}",
          file=sys.stderr, flush=True)


def _refused_by(closed: GateClosed) -> HeadRefused:
    """What a window is told where a ``stop`` or a ``release`` met what it
    asked for."""
    return HeadRefused(
        HeadRefusal.STOPPING if closed.by is ClosedBy.STOP
        else HeadRefusal.RELEASED)


def _read_failure(future: asyncio.Future) -> None:
    """Read how a turn or an opening failed, so that it counts as seen."""
    if not future.cancelled():
        future.exception()


def _opening() -> asyncio.Future:
    """What a load answers or fails once its agent stands or cannot.  Its
    failure counts as seen where nobody waits for it any more."""
    opened = asyncio.get_running_loop().create_future()
    opened.add_done_callback(_read_failure)
    return opened


async def _run_load(load: Awaitable[None], opened: asyncio.Future) -> None:
    """Run what a ``hold`` began, the load of its head or of its hand.  The
    head tells its failure."""
    try:
        await load
    except GateClosed:
        pass  # the stop or a release cut it
    finally:
        # A load that was cut leaves no command waiting.
        if not opened.done():
            opened.cancel()


@dataclass(eq=False)
class _Hold:
    """An unfinished load begun by a ``hold``: of the folder it asked for, or
    of that head's hand."""

    folder: str
    #: The session the ``hold`` was given.
    session: str | None
    opened: asyncio.Future
    #: The load of a hand, begun by its head's ``hold``.
    gives_hand: bool = False
    #: A release of this folder came since the admission.
    released: bool = False


class HeldHeads:
    """Every head of one Sakshi, found by its folder, and what answers two of
    its doors: the heads' door, a ``hold`` and a ``release``, each answered by
    its outcome, and the window's door, the listed heads, a reader of one's
    record, a prompt to one, answered by its turn's end, and that prompt's
    cancel."""

    def __init__(self, *, opener: AgentOpenerProtocol,
                 runtimes: Mapping[str, HeldRuntimeProtocol],
                 entries: HeldList,
                 bounds: HeldBounds,
                 report: Callable[[str, HoldReason], None],
                 report_not_compacted: Callable[[str], None],
                 write_address: Callable[[HeadIdentity, HeadAddress], None],
                 clock: Callable[[], float],
                 wall_clock: Callable[[], float],
                 sleep: Callable[[float], Awaitable[None]],
                 parent_environment: Mapping[str, str],
                 stop_scripts: StopScriptsProtocol | None = None,
                 prompt_scripts: PromptScriptsProtocol | None = None,
                 hand: Callable[[], HandSettings | None] | None = None,
                 ) -> None:
        self._opener = opener
        self._runtimes = runtimes
        self._entries = entries
        self._bounds = bounds
        self._report = report
        self._report_not_compacted = report_not_compacted
        self._write_address = write_address
        self._clock = clock
        self._wall_clock = wall_clock
        self._sleep = sleep
        self._parent_environment = parent_environment
        self._stop_scripts = stop_scripts
        self._prompt_scripts = prompt_scripts
        # Gives what a hand runs on at the call; with none, a ``hold`` gives no
        # hand.
        self._hand = hand
        self._heads: dict[str, HeldHead] = {}
        self._first_loads: list[asyncio.Task] = []
        # Each unfinished load a ``hold`` began, of its head or of its hand.
        # One record for each task, so a session two of them were given stays
        # taken until both have ended.
        self._holds: dict[asyncio.Task, _Hold] = {}
        # Each unfinished turn a window asked for, waiting or running.  It
        # belongs to no connection, so one that ends leaves it here.
        self._turns: set[asyncio.Task[TurnEnd]] = set()
        self._closed_to_new = False

    def head(self, folder: str) -> HeldHead:
        """The head of a folder, found or made, whether or not the folder is on
        the list."""
        head = self._heads.get(folder)
        if head is None:
            head = HeldHead(
                folder, opener=self._opener, runtimes=self._runtimes,
                entries=self._entries,
                bounds=self._bounds, report=self._report,
                report_not_compacted=self._report_not_compacted,
                write_address=self._write_address,
                clock=self._clock, wall_clock=self._wall_clock,
                sleep=self._sleep,
                parent_environment=self._parent_environment,
                stop_scripts=self._stop_scripts,
                prompt_scripts=self._prompt_scripts)
            head.listen(ContextCycle(folder, head=head, entries=self._entries))
            if self._closed_to_new:
                head.refuse_new()
            self._heads[folder] = head
        return head

    def start(self) -> None:
        """Begin the first load of every listed head, side by side.

        The heads are all made before any load begins, so their waits are
        counted from one moment and are one wait.
        """
        heads = [self.head(entry.folder) for entry in self._entries.entries()]
        for head in heads:
            self._first_loads.append(asyncio.get_running_loop().create_task(
                self._load_first(head)))

    async def hold(self, request: HeadsRequest) -> HeadsAnswer:
        """Lay what the request gives over the head's entry, or over none, and
        answer once the session is open and the entry written.

        What a hand runs on is read at this call, only where no hand of the
        head is listed and the folder is not a hand's own.  A settings file
        that cannot be used then refuses the request before a role is written.

        A head with no hand is given one first, where the settings name what
        it runs on and the folder is not a hand's own: the hand's load is begun
        and waited for until its session stands, not for its name or its start,
        and only then is the head's load admitted.  The hand is opened only
        where no entry of it is listed by then, so a listed hand keeps what it
        runs on.  A hand that fails to open answers the request with its
        failure, the head left as it is.  The ``hold`` that put the hand tells
        the head its sentence, which names the hand, whether or not roles were
        given.  The session a ``hold`` was given stays its folder's while the
        hand opens.

        Given roles are recorded before the load begins and stay recorded
        whatever the load gives; a record that is faulty or cannot be written
        refuses the request, with nothing loaded and no agent ended.  The roles
        are told after the answer: to a head whose agent stays only where they
        differ from the record's, and by a load that opens a session, where no
        start is owed, whether or not they differ, since an earlier ``hold``
        refused at its load has recorded them and told nobody.  Where a start
        is owed, the start alone goes.

        The load runs in a task of its own, so a command that is cancelled
        cuts only its own wait.  Raises ``HeadsUnanswered`` for a failure that
        is no refusal.
        """
        refusal = self._refusal(request)
        if refusal is not None:
            return HeadsAnswer(refusal, None)
        # No await from the refusal to the load's task: the session's start
        # hook reads the record while that load begins the session.
        hand_settings: HandSettings | None = None
        if (self._hand is not None
                and not identity_of_folder(request.folder).hand
                and self._entries.listed_hand(request.folder) is None):
            try:
                hand_settings = self._hand()
            except SettingsUnusable:
                return HeadsAnswer(HeadsRefusal.SETTINGS_UNUSABLE, None)
        differ = False
        if request.roles is not None:
            try:
                differ = write_roles(identity_of_folder(request.folder),
                                     request.roles)
            except TeamRecordFault as fault:
                _tell_unrecorded(request.folder, fault)
                return HeadsAnswer(HeadsRefusal.TEAM_RECORD_FAILED, None)
        head = self.head(request.folder)
        opened = _opening()
        record = _Hold(request.folder, request.session, opened)
        # The load lays it over the entry it finds when it runs.
        wish = _wish_of(request)
        self._begin(self._hold(record, head, wish, hand_settings,
                               request.roles is not None, differ), record)
        try:
            session = await asyncio.shield(opened)
        except AgentFailure as failure:
            return HeadsAnswer(HeadsRefusal(failure.reason.value), None)
        except GateClosed as closed:
            return HeadsAnswer(
                HeadsRefusal.STOPPING if closed.by is ClosedBy.STOP
                else HeadsRefusal.HEAD_NOT_LISTED, None)
        except WishRefused as refused:
            return HeadsAnswer(_LACKING[refused.lacks], None)
        except Exception as error:
            raise HeadsUnanswered from error
        return HeadsAnswer(None, session)

    async def release(self, request: HeadsRequest) -> HeadsAnswer:
        """Take the head off the list, and its listed hand with it, then end
        their agents side by side, and answer once both have ended.  A hand
        that is still opening and has no entry is taken too, its opening cut.
        A hand's folder takes the hand alone.  Every unfinished ``hold`` of a
        folder released here is cut, one that waits for its hand included.

        The heads are kept, so a folder never has a second gate.
        ``agent-not-ended`` of either end is the answer.  Raises
        ``HeadsUnanswered`` for a failure that is no refusal; entries that
        could not be taken off leave their heads held and listed.
        """
        refusal = self._refusal(request)
        if refusal is not None:
            return HeadsAnswer(refusal, None)
        folders = [request.folder]
        if not identity_of_folder(request.folder).hand:
            hand = hand_folder(request.folder)
            # A hand that is opening has no entry yet.
            if (self._entries.listed_hand(request.folder) is not None
                    or any(record.folder == hand
                           for record in self._holds.values())):
                folders.append(hand)
        heads = [self.head(folder) for folder in folders]
        try:
            self._entries.remove(*folders)
        except OSError as error:
            _tell_failure(request.folder, error)
            raise HeadsUnanswered from error
        # Neither the gate nor the list can tell a ``hold`` that waits for its
        # hand, once it wakes, that a release came.
        for record in self._holds.values():
            if record.folder in folders:
                record.released = True
        # No await since the removal: each head's gate closes at its
        # ``release`` call, so no act of either comes in between.
        outcomes = await asyncio.gather(
            *(head.release() for head in heads), return_exceptions=True)
        not_ended = False
        failed: BaseException | None = None
        for folder, outcome in zip(folders, outcomes):
            if not isinstance(outcome, BaseException):
                continue
            if (isinstance(outcome, AgentFailure)
                    and outcome.reason is HoldReason.AGENT_NOT_ENDED):
                not_ended = True
                continue
            _tell_failure(folder, outcome)
            if failed is None:
                failed = outcome
        if not_ended:
            return HeadsAnswer(HeadsRefusal.AGENT_NOT_ENDED, None)
        if failed is not None:
            raise HeadsUnanswered from failed
        return HeadsAnswer(None, None)

    def listed(self) -> list[WindowHead]:
        """Every listed head in the list's order, its title read afresh."""
        return [
            WindowHead(entry.folder,
                       str(identity_of_folder(entry.folder).repository),
                       head_title(entry.folder))
            for entry in self._entries.entries()]

    async def reader(self, folder: str) -> RecordReader:
        """A reader at the beginning of a listed head's record.  Where a load is
        under way it is given once an agent stands, not waiting for the start
        that load may owe.

        Raises ``HeadRefused`` for a head that is not on the list or not held,
        and where a ``stop`` or a ``release`` met the wait.
        """
        # Asked before a head is looked for: a text of any form may come here,
        # and looking for a head makes one.
        if self._entries.get(folder) is None:
            raise HeadRefused(HeadRefusal.NOT_LISTED)
        try:
            return await self.head(folder).reader()
        except NotHeld:
            raise HeadRefused(HeadRefusal.NOT_HELD) from None
        except GateClosed as closed:
            raise _refused_by(closed) from None

    async def prompt(self, folder: str, blocks: list,
                     sender: object | None, *,
                     window_text: str | None = None) -> str:
        """Hand the blocks to a listed head as one turn of this sender, and
        give the turn's stop reason once it has ended.

        The turn takes its place among the head's acts in the order the calls
        began.  A cancelled call gives up its own wait alone: the turn goes on,
        and one that waits is still handed over.

        Raises ``HeadRefused`` for a head that is not on the list or not held,
        for a turn that failed, with the provider's words, for one whose
        outcome was lost, and where a ``stop`` or a ``release`` met it.
        """
        # Asked before a head is looked for, as at a reader.
        if self._entries.get(folder) is None:
            raise HeadRefused(HeadRefusal.NOT_LISTED)
        turn = asyncio.get_running_loop().create_task(
            self.head(folder).turn(blocks, sender, window_text=window_text))
        self._turns.add(turn)
        turn.add_done_callback(self._turns.discard)
        # A failed turn whose window is gone is read by nobody else, and
        # asyncio would then report it on standard error, the provider's words
        # in it.
        turn.add_done_callback(_read_failure)
        # Not awaited directly: a cancellation of this call would reach the
        # turn, and ``HeldHead.turn`` withdraws a waiting act when its caller
        # is cancelled.  ``asyncio.wait`` leaves the task alone.
        await asyncio.wait({turn})
        try:
            return turn.result().stop_reason
        except NotHeld:
            raise HeadRefused(HeadRefusal.NOT_HELD) from None
        except GateClosed as closed:
            raise _refused_by(closed) from None
        except TurnFailed as failed:
            raise HeadRefused(HeadRefusal.FAILED, failed.detail) from None
        except TurnLost:
            raise HeadRefused(HeadRefusal.LOST) from None

    def cancel(self, folder: str, sender: object) -> None:
        """Cancel this sender's prompt to that head, one that waits or one that
        runs, and nothing else.  It returns at once and raises nothing."""
        # No head is made for a cancel, and the list is not asked: a head just
        # released may still be ending this sender's turn.
        head = self._heads.get(folder)
        if head is not None:
            head.cancel(sender)

    def close_to_new(self) -> None:
        """No head, and none made later, takes a new act; the acts already
        waiting or running go on."""
        self._closed_to_new = True
        for head in self._heads.values():
            head.refuse_new()

    async def stop(self) -> None:
        """Stop every head side by side, end the first loads and wait
        for the loads of the ``hold``s and for the turns the windows asked for,
        so that each of those has its outcome at this return.  The first error
        a head's stop gave is raised once every head has been stopped."""
        self.close_to_new()
        outcomes = await asyncio.gather(
            *(head.stop() for head in self._heads.values()),
            return_exceptions=True)
        for load in self._first_loads:
            load.cancel()
        await asyncio.gather(*self._first_loads, return_exceptions=True)
        # Not cancelled: the heads' stops have ended their acts, so each ends
        # by itself.
        await asyncio.gather(
            *self._holds, *self._turns, return_exceptions=True)
        for outcome in outcomes:
            if isinstance(outcome, Exception):
                raise outcome

    async def _load_first(self, head: HeldHead) -> None:
        """Load one listed head.  The head tells every other failure itself."""
        try:
            await head.load()
        except GateClosed:
            pass  # the stop cut it

    def _begin(self, load: Coroutine[object, object, None],
               record: _Hold) -> None:
        """Run a load of a ``hold`` in a task of its own, recorded until it has
        ended."""
        task = asyncio.get_running_loop().create_task(
            _run_load(load, record.opened))
        self._holds[task] = record
        task.add_done_callback(self._holds.pop)

    async def _hold(self, record: _Hold, head: HeldHead, wish: HeldWish,
                    hand_settings: HandSettings | None,
                    roles_given: bool, differ: bool) -> None:
        """Give the head of one ``hold`` its hand where it is to have one, then
        run its load, telling it its sentence where roles were given or this
        ``hold`` put the hand."""
        folder, opened = record.folder, record.opened
        put = False
        # Decided with no await before it: a gate that is closed goes straight
        # to the head's load, which refuses, and no hand is opened.
        if (hand_settings is not None and not record.released and head.admits
                and not identity_of_folder(folder).hand
                and self._entries.listed_hand(folder) is None):
            try:
                put = await self._give_hand(folder, hand_settings)
            except Exception as error:
                # The hand's head has told its own failure.
                opened.set_exception(
                    GateClosed(ClosedBy.RELEASE) if record.released else error)
                return
        if record.released:
            opened.set_exception(GateClosed(ClosedBy.RELEASE))
            return
        # No await from here to the load's admission.
        hand = self._entries.listed_hand(folder)
        tells_hand = put and hand is not None
        say = (head_sentence(folder, hand)
               if roles_given or tells_hand else None)
        await head.load(wish, opened, say=say,
                        say_standing=differ or tells_hand)

    async def _give_hand(self, folder: str,
                         setting: HandSettings) -> bool:
        """Have the hand of a head's folder stand, waiting for its session
        alone, and say whether this call is the one that put it.  An opening
        another ``hold`` of the head began is joined.  Raises what the hand's
        load failed with."""
        hand = hand_folder(folder)
        for record in self._holds.values():
            if (record.gives_hand and record.folder == hand
                    and not record.opened.done()):
                await asyncio.shield(record.opened)
                return False
        opened = _opening()
        wish = HeldWish(setting.runtime, setting.model, setting.effort, None,
                        False, only_unlisted=True)
        self._begin(self.head(hand).load(wish, opened),
                    _Hold(hand, None, opened, gives_hand=True))
        await asyncio.shield(opened)
        return True

    def _refusal(self, request: HeadsRequest) -> HeadsRefusal | None:
        """The first refusal that applies to a request, or none.  It awaits
        nothing."""
        if self._closed_to_new:
            return HeadsRefusal.STOPPING
        try:
            identity = identity_of_folder(request.folder)
        except FolderFormFault:
            return HeadsRefusal.INVALID_FOLDER
        if (request.command == "hold"
                and not os.path.isdir(identity.repository)):
            return HeadsRefusal.INVALID_FOLDER
        if (request.command == "hold" and identity.hand
                and request.roles is not None):
            return HeadsRefusal.HAND_HAS_ITS_HEADS_ROLES
        entry = self._entries.get(request.folder)
        if request.command == "release":
            return HeadsRefusal.HEAD_NOT_LISTED if entry is None else None
        lacks = lacking(_wish_of(request), entry)
        if lacks is not None:
            return _LACKING[lacks]
        if (request.session is not None
                and self._is_anothers(request.session, request.folder)):
            return HeadsRefusal.SESSION_ALREADY_LISTED
        return None

    def _is_anothers(self, session: str, folder: str) -> bool:
        """Whether a session is another folder's: listed for it, given to a
        ``hold`` of it that has not ended, or had by its head's agent."""
        entry = self._entries.holder_of(session)
        if entry is not None and entry.folder != folder:
            return True
        if any(record.session == session and record.folder != folder
               for record in self._holds.values()):
            return True
        return any(head.session == session and other != folder
                   for other, head in self._heads.items())
