"""The role step of a scenario: it calls the role the step names with the step's
template and the texts it names, reads the step's outcome from the player's
answer before it keeps anything of it, and keeps the answer in the call's copy,
`<name>.answer`. Where the answer ends in no outcome the step declares, the step
halts and keeps nothing of it.

A role the run names in `session_keys` goes on in its own session, kept in the
run's record by the role and the place of the scenario call that holds the step:
the step hands the player that session, keeps the one the player returns once
the answer is laid, removes it at an `ESCALATION`, and halts where another
player than the one it was kept under now plays the role. Any other role starts
a fresh session on every call.

A step that carries `keeps` also has its accepted answer kept as that round of
the run's task through the round-keeper port, checked before the player is
called; the step knows no task and hands the port the call's `named`.

The behaviour is docs/scenario-engine/scenario-engine.md, in its section
"A role".
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from pathlib import Path

from foundation.locator import HeadIdentity
from foundation.whole_file import write_whole

from .errors import EmptyAnswerError, HaltError
from .exchange import answer_copy, remove_call
from .instructions import compose_assignment, compose_instructions, role_opening
from .ports import (
    ESCALATION,
    AgentBackendProtocol,
    RoleSession,
    RoleSessionsProtocol,
    RoundKeeperProtocol,
    StepCall,
    StepResult,
)
from .protocol import _has_escalation, _last_signal
from .scenario_lookup import ResolvedText, fill_template, head_as_prose, text_name
from .step_outcomes import declared_outcomes, outcome_of

ROLE_PLACEHOLDERS = ("project", "team")


def _outcome(text: str, options: Mapping[str, str | tuple[str, ...]]) -> str | None:
    """The outcome of an answer that is not empty, from a step with these
    options; `None` where it ends in no outcome the step declares."""
    if _has_escalation(text):
        return ESCALATION
    outcomes = declared_outcomes(options)
    return outcome_of(outcomes, _last_signal(text, outcomes))


class RoleStep:
    """The step kind `role`: calls the role the step's value names through the
    runtime port and ends by the answer's last lines.

    A step ends in `ESCALATION` wherever that stands there. Otherwise one that
    declares `outcomes` ends in the last declared word there, or in `done` where
    it declares `done`, and an answer that ends in none of these halts it; one
    that declares none ends in `done`, whatever else those lines hold. The step
    removes the call's files at that halt alone. An escalation is returned as
    any outcome is, its answer kept in the copy, and the call's files stay for
    the caller.

    `session_keys` holds each role whose session goes on, with the key of the
    player that plays it now; `sessions` keeps those sessions by the place of
    the enclosing scenario call and the role's name, so the steps of one role in
    one call share a session and another call of the scenario starts anew. Such
    a role is handed the identity kept for it, `None` where none is; a session
    kept under another player halts the run before the player is called. After
    an answer the step accepts the copy is written first, then an escalation
    removes the role's session and any other outcome keeps the identity the
    player returned, with the step's place as the role's last turn. A call that
    raises changes no session, one whose answer is empty or ends in no declared
    outcome included. A role outside `session_keys` is handed no session, and
    none is read, kept or removed for it.

    A step whose options hold `keeps` asks `rounds` to check before the session
    is read and the player is called, and to keep the answer after the copy is
    written and before the session is kept or removed, for every answer the
    step accepts, an escalation included; an empty answer and one the step
    halts on are kept nowhere. The word is handed on as written, and with it the
    role's name as the step writes it and the seconds of the player's call.
    A step with no `keeps` calls neither.
    `rounds` is `None` for a call that declares no roadmap.

    The call opens with the sentence naming the role and the project,
    followed by the filled template; the texts the step names stand between the
    two, each under its name, laid as written. The template is filled over the
    call's `named`, the deposits' paths and the printed values, then the
    declared arguments, then `project` and `team`: an argument of the scenario
    holding the step is filled over a held name or value of the same word. A
    role step prints no value of its own."""

    def __init__(
        self,
        *,
        project_dir: Path,
        templates: Mapping[str, Path],
        texts: Mapping[str, ResolvedText],  # resolved name to its text
        player: AgentBackendProtocol,
        team: Sequence[HeadIdentity],
        calls: Path,
        arguments: Mapping[str, str],
        sessions: RoleSessionsProtocol,
        session_keys: Mapping[str, str],  # role whose session goes on to its player's key
        rounds: RoundKeeperProtocol | None,
    ) -> None:
        self._project_dir = project_dir
        self._templates = templates
        self._texts = texts
        self._player = player
        self._team = team
        self._calls = calls
        self._arguments = arguments
        self._sessions = sessions
        self._session_keys = session_keys
        self._rounds = rounds

    def __call__(self, call: StepCall) -> StepResult:
        word = call.options.get("keeps")
        if word is not None:
            # A step that keeps a round stands only in a scenario that declares the roadmap.
            assert self._rounds is not None
            self._rounds.check(call.named, word)
        name = "/".join(call.place)
        copy = answer_copy(self._calls, name)
        assignment = fill_template(self._templates[call.options["template"]], {
            **call.named,
            **self._arguments,
            "project": str(self._project_dir),
            "team": "; ".join(head_as_prose(head) for head in self._team),
        })
        names = (text_name(entry, self._arguments) for entry in call.options.get("texts", ()))
        prompt = compose_assignment(
            role_opening(call.value, str(self._project_dir)),
            [(resolved, self._texts[resolved].text) for resolved in names],
            assignment,
        )
        key = self._session_keys.get(call.value)
        session_id = None if key is None else self._kept_identity(call, key)
        started = time.monotonic()
        text, identity = self._player.run(
            role=call.value,
            prompt=prompt,
            cwd=str(self._project_dir),
            instructions=compose_instructions(None),
            session_id=session_id,
            exchange=name,
        )
        seconds = time.monotonic() - started
        if not text.strip():
            raise EmptyAnswerError(f"Agent returned an empty answer\n{copy}")
        outcome = _outcome(text, call.options)
        if outcome is None:
            # A head's answer that stands would be read again by the next start,
            # which would halt on it again and never ask the head anew.
            remove_call(self._calls, name)
            raise HaltError(
                f"The role {call.value!r} ended in no outcome its step declares\n"
                f"Step {name}\n"
                f"Declared outcomes: {list(declared_outcomes(call.options))!r}\n"
                f"Answer:\n{text}"
            )
        write_whole(copy, text)
        if word is not None:
            assert self._rounds is not None
            self._rounds.keep(
                call.named, word=word, place=call.place, text=text, seconds=seconds, role=call.value,
            )
        if key is not None:
            if outcome == ESCALATION:
                self._sessions.remove_session(call.under, call.value)
            else:
                self._sessions.keep_session(call.under, call.value, RoleSession(identity, key, call.place))
        return StepResult(outcome)

    def _kept_identity(self, call: StepCall, key: str) -> str | None:
        """The identity of the session kept for the step's role in the enclosing
        call, `None` where none is kept; one kept under another player than
        `key` raises `HaltError` and stays as it is."""
        kept = self._sessions.session(call.under, call.value)
        if kept is None:
            return None
        if kept.player != key:
            raise HaltError(
                "A role's session is kept under another player\n"
                f"Role {call.value!r}: its session was kept under {kept.player!r}, "
                f"and {key!r} plays it now\n"
                "Move the role back to the player its session was kept under, or start with --from-start"
            )
        return kept.identity
