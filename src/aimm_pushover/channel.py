"""Pushover notifications: a channel that sends through Pushover's message API."""

import html
import re
from dataclasses import dataclass
from logging import Logger
from typing import Any, ClassVar, Dict, List, Mapping, Type

import requests  # type: ignore
from ai_marketplace_monitor.notification import (
    CHANNEL,
    RECIPIENT,
    PushNotificationConfig,
    notification_field,
)

API_URL = "https://api.pushover.net/1/messages.json"
PROJECT_URL = "https://github.com/BoPeng/ai-marketplace-monitor"
# Pushover's limits, in characters
MAX_MESSAGE_LENGTH = 1024
MAX_TITLE_LENGTH = 250
MAX_URL_LENGTH = 512
MAX_URL_TITLE_LENGTH = 100
# application tokens and user (or group) keys are 30 letters and digits
KEY_PATTERN = re.compile(r"[A-Za-z0-9]{30}")


class PushoverError(RuntimeError):
    """A message Pushover did not accept.

    It has the response's ``status_code``. Its message never includes the token.
    """

    def __init__(self: "PushoverError", response: requests.Response, token: str) -> None:
        super().__init__(
            f"Pushover returned {response.status_code}: {error_detail(response, token)}"
        )
        self.status_code = response.status_code


def error_detail(response: requests.Response, token: str) -> str:
    """Pushover's ``errors``, else the start of the body, without the token."""
    try:
        data: Any = response.json()
    except ValueError:
        data = response.text
    if isinstance(data, dict) and isinstance(data.get("errors"), list):
        detail = "; ".join(str(x) for x in data["errors"])
    else:
        detail = str(data)
    return detail.replace(token, "***")[:200] if token else detail[:200]


# a Markdown escape, a link (its text may hold one level of brackets), or bold text
_MARKDOWN = re.compile(
    r"\\([\\`*_\[\]])|\[((?:\\.|[^\[\]\\]|\[[^\[\]]*\])*)\]\(([^()\s]+)\)|\*\*(.+?)\*\*"
)


def markdown_to_html(text: str) -> str:
    """The Markdown aimm writes (links, bold, escapes) as the HTML Pushover shows."""
    out: List[str] = []
    pos = 0
    for m in _MARKDOWN.finditer(text):
        out.append(html.escape(text[pos : m.start()], quote=False))
        if m.group(1) is not None:
            out.append(html.escape(m.group(1), quote=False))
        elif m.group(3) is not None:
            out.append(f'<a href="{html.escape(m.group(3))}">{markdown_to_html(m.group(2))}</a>')
        else:
            out.append(f"<b>{markdown_to_html(m.group(4))}</b>")
        pos = m.end()
    out.append(html.escape(text[pos:], quote=False))
    return "".join(out)


def _shorten(text: str, length: int) -> str:
    return text if len(text) <= length else text[: length - 1] + "…"


def _shorten_html(piece: str, length: int) -> str:
    """An HTML piece cut to ``length``, as plain text: a cut could leave a tag open."""
    text = html.unescape(re.sub(r"<[^>]+>", "", piece))

    def cut(keep: int) -> str:
        return html.escape(text[:keep], quote=False) + "…"

    # the most characters that fit once escaped
    low, high = 0, min(len(text), length - 1)
    while low < high:
        mid = (low + high + 1) // 2
        low, high = (mid, high) if len(cut(mid)) <= length else (low, mid - 1)
    return cut(low)


def split_message(pieces: List[str], length: int, is_html: bool) -> List[str]:
    """The pieces (listings) joined into as few messages of at most ``length`` as can be."""
    messages: List[str] = []
    for piece in pieces:
        if len(piece) > length:
            piece = _shorten_html(piece, length) if is_html else _shorten(piece, length)
        if messages and len(messages[-1]) + 2 + len(piece) <= length:
            messages[-1] += "\n\n" + piece
        else:
            messages.append(piece)
    return messages


@dataclass
class PushoverNotificationConfig(PushNotificationConfig):
    """Send notifications to the Pushover app on your phone or desktop.

    The section has your Pushover application's token; ``[user]`` has your user key (or a
    group key). Markdown messages are sent as Pushover's HTML.
    """

    notify_method = "pushover"
    display_name = "Pushover"
    type_description = "Pushover: push notifications to the Pushover app on your phone"
    required_fields: ClassVar[List[str]] = ["pushover_api_token", "pushover_user"]

    pushover_api_token: str | None = notification_field(CHANNEL)
    pushover_user: str | None = notification_field(RECIPIENT)

    def handle_pushover_api_token(self: "PushoverNotificationConfig") -> None:
        self.pushover_api_token = _check_key(self.pushover_api_token, "pushover_api_token")

    def handle_pushover_user(self: "PushoverNotificationConfig") -> None:
        self.pushover_user = _check_key(self.pushover_user, "pushover_user")

    @classmethod
    def starter_config(cls: Type["PushoverNotificationConfig"], name: str = "") -> str:
        return (
            f"[notification.{name or 'pushover'}]\n"
            'type = "pushover"\n'
            'pushover_api_token = "${PUSHOVER_API_TOKEN}"\n'
        )

    @classmethod
    def option_help(cls: Type["PushoverNotificationConfig"]) -> Mapping[str, Any]:
        return {
            "pushover_api_token": {
                "determine": (
                    "The API token of a Pushover application the user creates at "
                    "https://pushover.net/apps/build (any name, e.g. AI Marketplace Monitor)."
                ),
                "format": 'A ${VAR} reference, e.g. "${PUSHOVER_API_TOKEN}".',
                "secret": True,
            },
            "pushover_user": {
                "determine": (
                    "The user key shown on the user's Pushover dashboard "
                    "(https://pushover.net), or a delivery group's key. Set in [user]."
                ),
                "format": "30 letters and digits.",
            },
        }

    @classmethod
    def configure_tools(
        cls: Type["PushoverNotificationConfig"], provider: str
    ) -> List[Dict[str, Any]]:
        """The tools of aimm's configure chat: check a user key, send a test notification."""
        from .configure import tools

        return tools(provider)

    @classmethod
    def playbook(cls: Type["PushoverNotificationConfig"], kind: str) -> str:
        """What the configure chat's playbook says about setting up Pushover."""
        from .configure import playbook

        return playbook(kind)

    def send_message(
        self: "PushoverNotificationConfig",
        title: str,
        message: str,
        logger: Logger | None = None,
    ) -> bool:
        assert self.pushover_api_token is not None
        is_html = self.message_format == "markdown"
        signature = (
            f'Sent by <a href="{PROJECT_URL}">AI Marketplace Monitor</a>'
            if is_html
            else f"Sent by {PROJECT_URL}"
        )
        # listings are separated by blank lines: a message too long for Pushover is sent in
        # parts, each with as many listings as fit
        pieces = [markdown_to_html(x) if is_html else x for x in message.split("\n\n")]
        parts = split_message([*pieces, signature], MAX_MESSAGE_LENGTH, is_html)
        for idx, part in enumerate(parts):
            suffix = f" ({idx + 1}/{len(parts)})" if len(parts) > 1 else ""
            data: Dict[str, Any] = {
                "token": self.pushover_api_token,
                "user": self.pushover_user,
                "title": _shorten(title, MAX_TITLE_LENGTH - len(suffix)) + suffix,
                "message": part,
            }
            if is_html:
                data["html"] = 1
            if idx == 0:
                data.update(self._link())
            response = requests.post(API_URL, data=data, timeout=10)
            if not response.ok:
                raise PushoverError(response, self.pushover_api_token)
        # aimm logs the message it sent
        return True

    def _link(self: "PushoverNotificationConfig") -> Dict[str, str]:
        """The first listing of the message, which tapping the notification opens."""
        for listing in self.message_listings:
            url = listing.post_url.split("?")[0]
            if url and len(url) <= MAX_URL_LENGTH:
                return {
                    "url": url,
                    "url_title": _shorten(listing.title or "View listing", MAX_URL_TITLE_LENGTH),
                }
        return {}


def _check_key(value: Any, option: str) -> str | None:
    """A Pushover token or key, stripped; raise ValueError (without the value) if it is wrong."""
    if value is None:
        return None
    if not isinstance(value, str) or not KEY_PATTERN.fullmatch(value.strip()):
        raise ValueError(f"{option} must be a Pushover key of 30 letters and digits.")
    return value.strip()
