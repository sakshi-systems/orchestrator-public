"""The send of an alert to the person: it takes a text and its kind and sends
it where the settings list the kind. It knows nothing of who wrote the text.
Standard library only."""

from __future__ import annotations

import urllib.parse
import urllib.request
from typing import Protocol


# Alert types that report a task failure rather than a success.
_FAIL_ALERTS = {"task-fail"}

# Alert types that report an operational stop — not a task failure.
_HALT_ALERTS = {"stop"}

# Alert types that report an escalation — a judgment the run cannot make on its own.
_ESCALATION_ALERTS = {"escalation"}


class NotificationSettingsProtocol(Protocol):
    """The notification settings, read-only: what may be sent and
    where. The common settings and Sakshi's own settings both
    satisfy it."""

    telegram_bot_token: str | None
    telegram_chat_id: str | None
    telegram_alerts: list[str]


def notify(config: NotificationSettingsProtocol, text: str, alert_type: str) -> None:
    """Send a Telegram notification if alert_type is listed in config.telegram_alerts."""
    if alert_type not in config.telegram_alerts:
        return
    if not config.telegram_bot_token or not config.telegram_chat_id:
        return
    emoji = (
        "🔴" if alert_type in _FAIL_ALERTS
        else "🟡" if alert_type in _HALT_ALERTS
        else "🔵" if alert_type in _ESCALATION_ALERTS
        else "🟢"
    )
    send_telegram(config.telegram_bot_token, config.telegram_chat_id, f"{emoji} {text}")


def send_telegram(token: str, chat_id: str, text: str) -> None:
    """POST a message to a Telegram chat via the Bot API."""
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    try:
        urllib.request.urlopen(url, data=payload, timeout=10)
    except Exception as e:
        print(f"  [telegram] notification failed: {e}")
