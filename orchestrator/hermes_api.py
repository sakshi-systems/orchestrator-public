"""The Hermes agent backend: a role's turn as one call to a Hermes instance's API."""

from __future__ import annotations

import contextlib
import http.client
import json
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from .errors import NetworkError
from .instructions import with_execution_instructions

MAX_ATTEMPTS = 3
RETRY_DELAY = 30  # seconds

_SESSION_HEADER = "X-Hermes-Session-Id"


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """A redirect handler that follows nothing, so the key reaches no host but the instance's."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _build_opener() -> urllib.request.OpenerDirector:
    """Build the opener of a call: no proxy of the environment, no redirect followed."""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())


def _is_refused_connection(fault: Exception) -> bool:
    """Say whether a transport fault is a refused connection.

    `urllib` wraps a refusal and a reset alike in a `URLError`, so its `reason`
    decides, never its class.
    """
    if isinstance(fault, urllib.error.URLError):
        return isinstance(fault.reason, ConnectionRefusedError)
    return isinstance(fault, ConnectionRefusedError)


class HermesAgentBackend:
    """Hermes implementation of the agent-runtime port, for one instance.

    Carries out a role's turn as one synchronous request to the instance's API
    on this machine. The instance's key is read from its key file at call time
    and never appears in any message, error or evidence text. The assignment
    opens with a paragraph naming the project's tree, where he does the work.
    A call is made again only for a refused connection, since any other fault
    may leave his turn writing the tree. His turn has no bound. A new session
    is sent the instructions with the shared execution instructions laid before
    them.
    """

    def __init__(self, server: str, port: int, key_file: str) -> None:
        self.server = server
        self.port = port
        self.key_file = Path(key_file)

    def _read_key(self) -> str:
        """Read the instance's key at call time and validate it.

        A key file that cannot be read is a configuration fault naming the path;
        a key that could not be sent — bytes that are not UTF-8, empty, with
        interior whitespace, a line break or an ASCII control character, or with
        a character outside latin-1 — is a fault naming the path and a fixed
        reason, never the key. The invalid-key fault is raised outside any
        exception handler, so it carries no context and no cause.
        """
        try:
            raw = self.key_file.read_bytes()
        except OSError as e:
            raise RuntimeError(
                "Hermes instance key file could not be read\n"
                f"{self.key_file}\n{e}"
            ) from e
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            text = None
        if text is None:
            reason = "bytes that are not UTF-8"
        else:
            key = text.strip()
            if not key:
                reason = "no key"
            elif any(character.isspace() or ord(character) < 0x20 or ord(character) == 0x7F for character in key):
                reason = "interior whitespace or a line break"
            else:
                try:
                    key.encode("latin-1")
                except UnicodeEncodeError:
                    reason = "a character outside latin-1"
                else:
                    return key
        raise RuntimeError(
            "Hermes instance key file holds an invalid key\n"
            f"{self.key_file}\n{reason}"
        )

    def run(
        self,
        *,
        role: str,
        prompt: str,
        cwd: str,
        instructions: str,
        session_id: str | None = None,
        exchange: str,
    ) -> tuple[str, str]:
        key = self._read_key()
        opener = _build_opener()
        assignment = (
            f"The project's tree is at {cwd}. It is the run's own, and the work is done there. "
            "Where there is no such tree on your machine, do nothing: say so and end your "
            f"answer with the line ESCALATION.\n\n{prompt}"
        )
        session = session_id if session_id is not None else str(uuid.uuid4())

        for attempt in range(1, MAX_ATTEMPTS + 1):
            # The system message precedes the user message on every attempt of a
            # new session: only a refused connection is tried again, and such an
            # attempt never reached his server, so the instructions go with each
            # attempt. A continued session already carries them.
            if session_id is None:
                messages = [
                    {"role": "system", "content": with_execution_instructions(instructions)},
                    {"role": "user", "content": assignment},
                ]
            else:
                messages = [{"role": "user", "content": assignment}]

            body = json.dumps({"model": "hermes-agent", "messages": messages}).encode("utf-8")
            request = urllib.request.Request(
                f"http://{self.server}:{self.port}/v1/chat/completions",
                data=body,
                headers={
                    "Authorization": f"Bearer {key}",
                    _SESSION_HEADER: session,
                    "Content-Type": "application/json",
                },
                method="POST",
            )

            try:
                with opener.open(request) as response:
                    echoed = response.headers.get(_SESSION_HEADER)
                    raw = response.read()
                    return self._answer(raw, echoed), echoed
            except urllib.error.HTTPError as e:
                status = e.code
                if status >= 500:
                    raise NetworkError(
                        "Hermes call failed; his turn may still be working in the tree\n"
                        f"instance at {self.server}:{self.port}\n"
                        f"last status: {status}"
                    )
                raw = None
                with contextlib.suppress(OSError, ValueError, http.client.HTTPException):
                    raw = e.read()
                self._defect_status(status, raw)
            except (OSError, http.client.HTTPException) as e:
                # Only a refused connection is known not to have started a turn.
                # A reset, a connection closed with no answer or an incomplete
                # body may leave one writing the tree, so no second request.
                if not _is_refused_connection(e):
                    raise NetworkError(
                        "Hermes call failed; his turn may still be working in the tree\n"
                        f"instance at {self.server}:{self.port}\n"
                        f"last fault: {type(e).__name__}: {e}"
                    )
                if attempt < MAX_ATTEMPTS:
                    self._wait(attempt)
                    continue
                raise NetworkError(
                    "Hermes transport failure persisted through retries\n"
                    f"instance at {self.server}:{self.port}\n"
                    f"last fault: {type(e).__name__}: {e}"
                )

        raise NetworkError(
            "Hermes transport failure persisted through retries\n"
            f"instance at {self.server}:{self.port}"
        )

    def _wait(self, attempt: int) -> None:
        print(f">>> Hermes transport failure, retrying in {RETRY_DELAY}s (attempt {attempt}/{MAX_ATTEMPTS})...")
        time.sleep(RETRY_DELAY)

    def _answer(self, raw: bytes, echoed_session: str | None) -> str:
        """Read a 200 answer: the first choice's message content, under the echoed session id."""
        if not echoed_session:
            raise RuntimeError(
                "Hermes response carries no session id\n"
                f"instance at {self.server}:{self.port}"
            )
        try:
            payload = json.loads(raw.decode("utf-8", "replace"))
        except ValueError as e:
            raise RuntimeError(
                "Hermes response is not valid JSON\n"
                f"instance at {self.server}:{self.port}"
            ) from e
        choices = payload.get("choices") if isinstance(payload, dict) else None
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise RuntimeError(
                "Hermes response carries no choices\n"
                f"instance at {self.server}:{self.port}"
            )
        message = choices[0].get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise RuntimeError(
                "Hermes response carries no message content\n"
                f"instance at {self.server}:{self.port}"
            )
        return content

    def _defect_status(self, status: int, raw: bytes | None) -> None:
        """Surface an error status as a defect naming the status and the error's code, never the key."""
        code = None
        if raw:
            with contextlib.suppress(OSError, ValueError):
                payload = json.loads(raw.decode("utf-8", "replace"))
                error = payload.get("error") if isinstance(payload, dict) else None
                if isinstance(error, dict) and isinstance(error.get("code"), str):
                    code = error["code"]
        detail = f"code: {code}" if code is not None else "code: (none in the response)"
        raise RuntimeError(
            "Hermes instance answered with an error status\n"
            f"status: {status}\n"
            f"{detail}"
        )
