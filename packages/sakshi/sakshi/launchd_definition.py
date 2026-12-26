"""Pure values shared by launchd service definitions."""

LABEL = "sakshi-systems.sakshi"


def job_policy(label: str) -> dict[str, object]:
    return {
        "Label": label,
        "RunAtLoad": True,
        "KeepAlive": {"SuccessfulExit": False},
        "ExitTimeOut": 60,
    }
