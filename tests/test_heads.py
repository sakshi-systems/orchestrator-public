"""A hosted head's turn port: the failure values a sender branches on and
the error that carries them."""

from orchestrator.heads import HeadTurnError, HeadTurnFailure

def test_error_carries_failure_and_detail() -> None:
    error = HeadTurnError(HeadTurnFailure.SESSION_NOT_SAVED_HERE,
                          "no transcript for 3f2b8a10")
    assert error.failure is HeadTurnFailure.SESSION_NOT_SAVED_HERE
    assert error.detail == "no transcript for 3f2b8a10"
    assert str(error) == "session-not-saved-here: no transcript for 3f2b8a10"
