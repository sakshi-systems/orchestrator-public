"""Tests for sakshi.github_app: the two questions over the library's own mock
transport and a key made here, with no network."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator, Callable
from pathlib import Path

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from sakshi import github_app as github_app_module
from sakshi.github_app import GitHubApp, GitHubAppError, Installation

APP_ID = 4242
OWNER = "some-owner"
INSTALLATION_ID = 77
MOMENT = 1_800_000_000.75
#: A token to be looked for in the words of an error.
SECRET = "ghs_SecretToken0123456789"

INSTALLATION = {"id": INSTALLATION_ID, "app_slug": "sakshi-app"}
TOKEN = {"token": SECRET}


def _private_pem(key: rsa.RSAPrivateKey, passphrase: bytes | None) -> bytes:
    encryption = (
        serialization.NoEncryption() if passphrase is None
        else serialization.BestAvailableEncryption(passphrase))
    return key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        encryption)


@pytest.fixture(scope="module")
def rsa_key() -> rsa.RSAPrivateKey:
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def pem(rsa_key) -> bytes:
    return _private_pem(rsa_key, None)


@pytest.fixture
def key_path(tmp_path, pem) -> Path:
    path = tmp_path / "app.pem"
    path.write_bytes(pem)
    return path


class Answers:
    """A handler that remembers each request and gives the answers in turn."""

    def __init__(self, *answers: httpx.Response) -> None:
        self.requests: list[httpx.Request] = []
        self._answers = list(answers)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return self._answers.pop(0)


def _app(key: Path, handler: Callable,
         now: Callable[[], float] = lambda: MOMENT) -> GitHubApp:
    return GitHubApp(app_id=APP_ID, key=key, owner=OWNER, now=now,
                     transport=httpx.MockTransport(handler))


def _installation(app: GitHubApp) -> Installation:
    return asyncio.run(app.installation())


def _token(app: GitHubApp) -> str:
    return asyncio.run(app.token(INSTALLATION_ID))


QUESTIONS = pytest.mark.parametrize(
    "ask", [_installation, _token], ids=["installation", "token"])


def _jwt_of(request: httpx.Request) -> str:
    return request.headers["Authorization"].removeprefix("Bearer ")


def _claims_of(request: httpx.Request, key: rsa.RSAPrivateKey) -> dict:
    # The moment is a handed one, so the real clock judges neither end.
    return jwt.decode(
        _jwt_of(request), key.public_key(), algorithms=["RS256"],
        options={"verify_exp": False, "verify_iat": False})


def _words_of_failure(ask: Callable, app: GitHubApp) -> str:
    with pytest.raises(GitHubAppError) as caught:
        ask(app)
    return str(caught.value)


def _assert_no_secrets(
        words: str, requests: list[httpx.Request], pem: bytes) -> None:
    assert requests
    for request in requests:
        assert _jwt_of(request) not in words
    for line in pem.decode("ascii").splitlines():
        assert line not in words


# The requests as they are sent.


@pytest.mark.parametrize(
    ("ask", "answer", "method", "address", "value"),
    [
        (_installation, httpx.Response(200, json=INSTALLATION), "GET",
         f"https://api.github.com/users/{OWNER}/installation",
         Installation(INSTALLATION_ID, "sakshi-app")),
        (_token, httpx.Response(201, json=TOKEN), "POST",
         f"https://api.github.com/app/installations/{INSTALLATION_ID}"
         "/access_tokens", SECRET),
    ],
    ids=["installation", "token"])
def test_a_question_is_sent_signed_and_gives_the_answers_value(
        key_path, rsa_key, ask, answer, method, address, value):
    handler = Answers(answer)

    assert ask(_app(key_path, handler)) == value

    [request] = handler.requests
    assert request.method == method
    assert str(request.url) == address
    assert request.headers["Authorization"].startswith("Bearer ")
    assert request.headers["Accept"] == "application/vnd.github+json"
    assert _claims_of(request, rsa_key) == {
        "iat": int(MOMENT) - 60,
        "exp": int(MOMENT) + 540,
        "iss": str(APP_ID),
    }


def test_the_jwt_is_made_anew_by_the_key_as_it_lies_then(
        tmp_path, pem, rsa_key):
    handler = Answers(httpx.Response(200, json=INSTALLATION),
                      httpx.Response(201, json=TOKEN))
    path = tmp_path / "laid-later.pem"
    moments = iter([1_000_000.0, 1_000_100.0])
    app = _app(path, handler, now=lambda: next(moments))
    path.write_bytes(pem)

    _installation(app)
    _token(app)

    issued = [_claims_of(request, rsa_key)["iat"]
              for request in handler.requests]
    assert issued == [1_000_000 - 60, 1_000_100 - 60]


# Answers that went right in status and not in form.


_NOT_AN_OBJECT = [
    pytest.param(f"not JSON {SECRET}".encode("ascii"), id="no-json"),
    pytest.param(json.dumps([SECRET]).encode("ascii"), id="a-list"),
]


def _body(**fields: object) -> bytes:
    """A JSON object with the fields, and a token beside them."""
    return json.dumps({"beside": SECRET, **fields}).encode("utf-8")


@pytest.mark.parametrize("content", [
    *_NOT_AN_OBJECT,
    pytest.param(_body(app_slug="sakshi-app"), id="id-missing"),
    pytest.param(_body(id=True, app_slug="sakshi-app"), id="id-true"),
    pytest.param(_body(id=0, app_slug="sakshi-app"), id="id-zero"),
    pytest.param(_body(id=-7, app_slug="sakshi-app"), id="id-negative"),
    pytest.param(_body(id="77", app_slug="sakshi-app"), id="id-string"),
    pytest.param(_body(id=77.0, app_slug="sakshi-app"), id="id-float"),
    pytest.param(_body(id=77), id="slug-missing"),
    pytest.param(_body(id=77, app_slug=""), id="slug-empty"),
    pytest.param(_body(id=77, app_slug=7), id="slug-no-string"),
    pytest.param(_body(id=77, app_slug=f"{SECRET} app"), id="slug-space"),
    pytest.param(_body(id=77, app_slug="sakshi[bot]"), id="slug-sign"),
])
def test_an_installation_not_in_form_quotes_nothing(key_path, content):
    handler = Answers(httpx.Response(200, content=content))

    words = _words_of_failure(_installation, _app(key_path, handler))

    assert words == (f"the installation of {OWNER}: "
                     "the answer is not in the form asked for")


@pytest.mark.parametrize("content", [
    *_NOT_AN_OBJECT,
    pytest.param(_body(), id="token-missing"),
    pytest.param(_body(token=""), id="token-empty"),
    pytest.param(_body(token=[SECRET]), id="token-no-string"),
    pytest.param(_body(token=f"{SECRET} more"), id="token-space"),
    pytest.param(_body(token=f"{SECRET}\n"), id="token-newline"),
    pytest.param(_body(token=f"{SECRET}é"), id="token-not-ascii"),
])
def test_a_token_not_in_form_quotes_nothing(key_path, content):
    handler = Answers(httpx.Response(201, content=content))

    words = _words_of_failure(_token, _app(key_path, handler))

    assert words == ("the token of the installation: "
                     "the answer is not in the form asked for")


@QUESTIONS
def test_a_broken_answer_is_told_without_the_librarys_words(key_path, ask):
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError(
            f"illegal chunk header: {SECRET}", request=request)

    words = _words_of_failure(ask, _app(key_path, broken))

    assert words.endswith(": the answer came broken or cut short")
    assert SECRET not in words


# Wrong statuses.


@pytest.mark.parametrize(
    ("ask", "name"),
    [(_installation, f"the installation of {OWNER}"),
     (_token, "the token of the installation")],
    ids=["installation", "token"])
def test_an_errors_status_and_message_are_in_the_words(
        key_path, pem, ask, name):
    handler = Answers(
        httpx.Response(401, json={"message": "Bad credentials"}))

    words = _words_of_failure(ask, _app(key_path, handler))

    assert words == f"{name}: GitHub answered 401: Bad credentials"
    _assert_no_secrets(words, handler.requests, pem)


@pytest.mark.parametrize("content", [
    pytest.param(b"<html>Bad gateway</html>", id="no-json"),
    pytest.param(b'{"message": 7}', id="message-no-string"),
    pytest.param(b'["message"]', id="a-list"),
    pytest.param(b"", id="empty"),
])
@QUESTIONS
def test_an_error_without_a_message_leaves_the_status(key_path, ask, content):
    handler = Answers(httpx.Response(502, content=content))

    words = _words_of_failure(ask, _app(key_path, handler))

    assert words.endswith(": GitHub answered 502")


def test_no_installation_names_the_owner(key_path):
    handler = Answers(httpx.Response(404, json={"message": "Not Found"}))

    words = _words_of_failure(_installation, _app(key_path, handler))

    assert OWNER in words
    assert "404: Not Found" in words


@QUESTIONS
def test_a_redirect_is_a_failure_and_is_not_followed(key_path, ask):
    handler = Answers(
        httpx.Response(301, headers={"Location": "https://api.github.com/x"}),
        httpx.Response(200, json=INSTALLATION))

    words = _words_of_failure(ask, _app(key_path, handler))

    assert words.endswith(": GitHub answered 301")
    assert len(handler.requests) == 1


@pytest.mark.parametrize(
    ("ask", "answer", "status"),
    [(_installation, httpx.Response(201, json=INSTALLATION), 201),
     (_token, httpx.Response(200, json=TOKEN), 200)],
    ids=["installation", "token"])
def test_the_other_questions_right_status_is_a_failure(
        key_path, pem, ask, answer, status):
    handler = Answers(answer)

    words = _words_of_failure(ask, _app(key_path, handler))

    assert words.endswith(f": GitHub answered {status}")
    assert SECRET not in words
    _assert_no_secrets(words, handler.requests, pem)


# A request that does not come through.


@pytest.mark.parametrize(
    ("said", "told"),
    [("the network is down", "the network is down"), ("", "ConnectError")],
    ids=["with-words", "without-words"])
@QUESTIONS
def test_a_transport_failure_is_told_in_the_librarys_words(
        key_path, pem, ask, said, told):
    requests: list[httpx.Request] = []

    def unreachable(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        raise httpx.ConnectError(said, request=request)

    words = _words_of_failure(ask, _app(key_path, unreachable))

    assert words.endswith(f": {told}")
    _assert_no_secrets(words, requests, pem)


# The key.


def _no_key(key: rsa.RSAPrivateKey) -> bytes | None:
    return None


def _garbage(key: rsa.RSAPrivateKey) -> bytes:
    return b"nothing that could be taken for a key\n"


def _with_passphrase(key: rsa.RSAPrivateKey) -> bytes:
    return _private_pem(key, b"a passphrase")


def _public(key: rsa.RSAPrivateKey) -> bytes:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM,
        serialization.PublicFormat.SubjectPublicKeyInfo)


@pytest.mark.parametrize(
    "content_of", [_no_key, _garbage, _with_passphrase, _public],
    ids=["absent", "garbage", "passphrase", "public"])
@QUESTIONS
def test_a_key_that_cannot_sign_is_named_and_nothing_is_sent(
        tmp_path, rsa_key, ask, content_of):
    path = tmp_path / "bad.pem"
    content = content_of(rsa_key)
    if content is not None:
        path.write_bytes(content)
    handler = Answers()

    words = _words_of_failure(ask, _app(path, handler))

    assert words.startswith(f"the key {path}: ")
    for line in (content or b"").decode("ascii").splitlines():
        assert line not in words
    assert handler.requests == []


# The bound and a cancel.


def test_an_answer_whose_pieces_outlast_the_bound_fails_by_it(
        key_path, monkeypatch):
    # Each piece comes well within the bound, and all of them well after it.
    bound = 0.5
    monkeypatch.setattr(github_app_module, "_REQUEST_BOUND", bound)

    async def pieces() -> AsyncIterator[bytes]:
        for _ in range(40):
            await asyncio.sleep(0.05)
            yield b" "
        yield json.dumps(TOKEN).encode("ascii")

    handler = Answers(httpx.Response(201, content=pieces()))

    words = _words_of_failure(_token, _app(key_path, handler))

    assert words == ("the token of the installation: "
                     f"no answer came within {bound} seconds")


def test_a_cancel_ends_a_request_under_way(key_path):
    async def scenario() -> None:
        begun = asyncio.Event()

        async def hanging(request: httpx.Request) -> httpx.Response:
            begun.set()
            await asyncio.Event().wait()
            raise AssertionError("the wait ended by itself")

        task = asyncio.create_task(_app(key_path, hanging).installation())
        await begun.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())
