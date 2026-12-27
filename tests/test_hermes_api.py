"""The Hermes agent backend: a role's turn as one measured call to a local stand-in of his API."""

import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from orchestrator import hermes_api
from orchestrator.errors import NetworkError
from orchestrator.hermes_api import HermesAgentBackend
from orchestrator.instructions import load_shared_prompt
from orchestrator.roles import AgentRole

KEY = "stand-key-never-to-appear"


class _Stand:
    """A local threaded HTTP stand-in for one Hermes instance, scripted per response.

    Each request is served on its own thread and recorded when it arrives; a test
    that waits for the Nth arrival waits on the condition the handler notifies,
    under a bound that fails.
    """

    def __init__(self, port: int = 0):
        self.requests = []
        self.script = []
        self.serve_sleep = 0.0
        self.truncate_body = 0
        self.close_unanswered = False
        self.condition = threading.Condition()
        handler = type("Handler", (_Handler,), {"stand": self})
        self.server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host, self.port = self.server.server_address

    def record(self, request):
        with self.condition:
            self.requests.append(request)
            self.condition.notify_all()

    def wait_for(self, count, timeout=10.0):
        """Wait until `count` requests have arrived, or fail under the bound."""
        with self.condition:
            deadline = time.monotonic() + timeout
            while len(self.requests) < count:
                remaining = deadline - time.monotonic()
                assert remaining > 0, f"the stand saw {len(self.requests)} of {count} arrivals"
                self.condition.wait(remaining)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def reply(self, status=200, body=None, session="echoed-session", raw=None, headers=None):
        self.script.append((status, body, session, raw, headers or {}))


class _Handler(BaseHTTPRequestHandler):
    stand: _Stand

    def do_GET(self):
        time.sleep(self.stand.serve_sleep)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        self.stand.record(SimpleNamespace(
            path=self.path,
            authorization=self.headers.get("Authorization"),
            session=self.headers.get("X-Hermes-Session-Id"),
            content_type=self.headers.get("Content-Type"),
            body=body,
        ))
        if self.stand.close_unanswered:
            return
        if self.stand.serve_sleep:
            time.sleep(self.stand.serve_sleep)
        status, body, session, raw_body, extra_headers = (
            self.stand.script.pop(0) if self.stand.script
            else (200, {}, "echoed-session", None, {})
        )
        payload = raw_body if raw_body is not None else json.dumps(body).encode()
        self.send_response(status)
        for name, value in extra_headers.items():
            self.send_header(name, value)
        if session is not None:
            self.send_header("X-Hermes-Session-Id", session)
        self.send_header("Content-Type", "application/json")
        length = len(payload) + self.stand.truncate_body
        self.send_header("Content-Length", str(length))
        self.end_headers()
        if self.stand.truncate_body:
            self.wfile.write(payload[: len(payload) // 2])
            self.close_connection = True
        else:
            self.wfile.write(payload)

    def log_message(self, *args):
        pass


@pytest.fixture
def stand():
    a_stand = _Stand()
    yield a_stand
    a_stand.close()


@pytest.fixture
def key_file(tmp_path):
    path = tmp_path / "keys" / "main"
    path.parent.mkdir()
    path.write_text(f"{KEY}\n")
    return path


def _backend(stand, key_file):
    return HermesAgentBackend(stand.host, stand.port, str(key_file))


def _answer(content="his answer", session="echoed-session"):
    return {
        "choices": [{"message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
    }


def test_a_new_session_sends_the_instructions_and_returns_the_echoed_session(tmp_path, stand, key_file):
    stand.reply(body=_answer(), session="a-session-of-his-own")
    backend = _backend(stand, key_file)

    text, session = backend.run(exchange="plans/01-slug", 
        role=AgentRole.PLANNER, prompt="Plan the task.", cwd=str(tmp_path),
        instructions="the role's instructions", session_id=None,
    )

    assert text == "his answer"
    assert session == "a-session-of-his-own"
    (request,) = stand.requests
    assert request.path == "/v1/chat/completions"
    assert request.authorization == f"Bearer {KEY}"
    assert request.content_type == "application/json"
    assert request.body["model"] == "hermes-agent"
    assert [m["role"] for m in request.body["messages"]] == ["system", "user"]
    sent = load_shared_prompt("execution") + "\n\n---\n\n" + "the role's instructions"
    assert request.body["messages"][0]["content"] == sent
    user = request.body["messages"][1]["content"]
    assert user.startswith(f"The project's tree is at {tmp_path}. ")
    assert user.endswith("\n\nPlan the task.")
    uuid.UUID(request.session)  # a new session name is a uuid


def test_a_continued_session_sends_the_user_message_alone(tmp_path, stand, key_file):
    stand.reply(body=_answer(), session="the-given-session")
    backend = _backend(stand, key_file)

    text, session = backend.run(exchange="plans/01-slug", 
        role=AgentRole.CODE_REVIEWER, prompt="Review the changes.", cwd=str(tmp_path),
        instructions="the role's instructions", session_id="the-given-session",
    )

    assert (text, session) == ("his answer", "the-given-session")
    (request,) = stand.requests
    assert request.session == "the-given-session"
    assert [m["role"] for m in request.body["messages"]] == ["user"]
    user = request.body["messages"][0]["content"]
    assert user.startswith(f"The project's tree is at {tmp_path}. ")
    assert user.endswith("\n\nReview the changes.")


def test_the_assignment_is_the_tree_s_paragraph_a_blank_line_and_the_prompt(tmp_path, stand, key_file):
    stand.reply(body=_answer(), session="echoed-session")
    backend = _backend(stand, key_file)

    backend.run(exchange="plans/01-slug", role=AgentRole.PLANNER, prompt="Plan the task.", cwd=str(tmp_path), instructions="i")

    (request,) = stand.requests
    assert request.body["messages"][-1]["content"] == (
        f"The project's tree is at {tmp_path}. It is the run's own, and the work is done there. "
        "Where there is no such tree on your machine, do nothing: say so and end your answer "
        "with the line ESCALATION."
        "\n\n"
        "Plan the task."
    )


@pytest.mark.parametrize("status,session_id", [(500, None), (502, "the-given-session")])
def test_a_5xx_halts_at_once_and_is_not_sent_twice(tmp_path, stand, key_file, monkeypatch, status, session_id):
    monkeypatch.setattr(hermes_api, "RETRY_DELAY", 0)
    stand.reply(status=status, body={}, session=None)
    backend = _backend(stand, key_file)

    with pytest.raises(NetworkError) as caught:
        backend.run(exchange="plans/01-slug", role=AgentRole.PLANNER, prompt="p", cwd=str(tmp_path), instructions="i", session_id=session_id)

    assert str(caught.value).splitlines() == [
        "Hermes call failed; his turn may still be working in the tree",
        f"instance at {stand.host}:{stand.port}",
        f"last status: {status}",
    ]
    assert len(stand.requests) == 1


def test_a_refused_connection_is_made_again_and_answers(tmp_path, key_file, monkeypatch):
    # A port nothing listens on until the wait between the attempts opens a stand there.
    free = _Stand()
    free.close()
    late = []

    def open_the_stand(_seconds):
        a_stand = _Stand(free.port)
        a_stand.reply(body=_answer(), session="echoed-session")
        late.append(a_stand)

    monkeypatch.setattr(hermes_api, "time", SimpleNamespace(sleep=open_the_stand))
    attempts = []
    build_opener = hermes_api._build_opener

    def recording_opener():
        opener = build_opener()

        def open_recorded(request):
            attempts.append(request)
            return opener.open(request)

        return SimpleNamespace(open=open_recorded)

    monkeypatch.setattr(hermes_api, "_build_opener", recording_opener)
    backend = _backend(free, key_file)

    try:
        text, session = backend.run(exchange="plans/01-slug", 
            role=AgentRole.PLAN_REVIEWER, prompt="p", cwd=str(tmp_path),
            instructions="i", session_id=None,
        )
    finally:
        for a_stand in late:
            a_stand.close()

    assert (text, session) == ("his answer", "echoed-session")
    bodies = [json.loads(request.data) for request in attempts]
    assert [[m["role"] for m in body["messages"]] for body in bodies] == [
        ["system", "user"], ["system", "user"],
    ]
    sent = load_shared_prompt("execution") + "\n\n---\n\n" + "i"
    assert all(body["messages"][0]["content"] == sent for body in bodies)
    sessions = {request.get_header("X-hermes-session-id") for request in attempts}
    assert len(sessions) == 1 and uuid.UUID(sessions.pop())


def test_a_connection_closed_with_no_answer_is_not_sent_twice(tmp_path, stand, key_file, monkeypatch):
    monkeypatch.setattr(hermes_api, "RETRY_DELAY", 0)
    stand.close_unanswered = True
    backend = _backend(stand, key_file)

    with pytest.raises(NetworkError) as caught:
        backend.run(exchange="plans/01-slug", role=AgentRole.PLANNER, prompt="p", cwd=str(tmp_path), instructions="i")

    lines = str(caught.value).splitlines()
    assert lines[0] == "Hermes call failed; his turn may still be working in the tree"
    assert lines[1] == f"instance at {stand.host}:{stand.port}"
    assert lines[2].startswith("last fault: ")
    assert len(stand.requests) == 1


@pytest.mark.parametrize("key,reason", [
    ("stand key\n", "interior whitespace or a line break"),
    ("ключ-стенда\n", "a character outside latin-1"),
    ("\n", "no key"),
])
def test_an_invalid_key_is_a_fault_naming_the_path_and_reason_and_never_the_key(
    tmp_path, stand, key_file, key, reason,
):
    key_file.write_text(key)
    backend = _backend(stand, key_file)

    with pytest.raises(RuntimeError) as caught:
        backend.run(exchange="plans/01-slug", role=AgentRole.PLANNER, prompt="p", cwd=str(tmp_path), instructions="i")

    message = str(caught.value)
    lines = message.splitlines()
    assert lines[0] == "Hermes instance key file holds an invalid key"
    assert lines[1] == str(key_file)
    assert lines[2] == reason
    for line in key.splitlines():
        if line.strip():
            assert line.strip() not in message
    assert stand.requests == []


def test_no_proxy_is_honoured_and_the_key_stays_with_the_instance(tmp_path, stand, key_file, monkeypatch):
    proxy = _Stand()
    try:
        monkeypatch.setenv("http_proxy", f"http://{proxy.host}:{proxy.port}")
        monkeypatch.setenv("HTTP_PROXY", f"http://{proxy.host}:{proxy.port}")
        monkeypatch.delenv("no_proxy", raising=False)
        monkeypatch.delenv("NO_PROXY", raising=False)
        stand.reply(body=_answer(), session="echoed-session")
        backend = _backend(stand, key_file)

        text, _ = backend.run(exchange="plans/01-slug", role=AgentRole.PLANNER, prompt="p", cwd=str(tmp_path), instructions="i")

        assert text == "his answer"
        stand.wait_for(1)
        assert proxy.requests == []
        assert stand.requests[0].authorization == f"Bearer {KEY}"
    finally:
        proxy.close()
