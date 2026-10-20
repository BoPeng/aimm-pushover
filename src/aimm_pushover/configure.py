"""The tools and playbook text this channel adds to aimm's configure chat.

aimm-configure calls ``PushoverNotificationConfig.configure_tools`` and ``playbook``; the tools
are plain dicts, so this module needs no import of aimm-configure. Each ``run`` gets the values
in effect of the section (with ``[user]``'s values under it, ``${VAR}`` read) and finds values
for the AI to set; it never changes the configuration.
"""

import os
from dataclasses import fields
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Type

import requests  # type: ignore

if TYPE_CHECKING:
    from .channel import PushoverNotificationConfig

TOKEN_ENV = "PUSHOVER_API_TOKEN"
VALIDATE_URL = "https://api.pushover.net/1/users/validate.json"
TIMEOUT = 10
TEST_TITLE = "AI Marketplace Monitor test"
TEST_MESSAGE = (
    "This is a test message from AI Marketplace Monitor. If you can read it, Pushover "
    "notifications work."
)


def _cls() -> Type["PushoverNotificationConfig"]:
    from .channel import PushoverNotificationConfig

    return PushoverNotificationConfig


def channel(section: Mapping[str, Any], **override: Any) -> "PushoverNotificationConfig":
    """The channel of a section's values; the token from PUSHOVER_API_TOKEN if it has none."""
    cls = _cls()
    allowed = {f.name for f in fields(cls)} - {"name"}
    values = {k: v for k, v in section.items() if k in allowed and v is not None}
    values.update({k: v for k, v in override.items() if v})
    if not values.get("pushover_api_token"):
        values["pushover_api_token"] = os.environ.get(TOKEN_ENV) or None
    if not values.get("pushover_api_token"):
        raise ValueError(
            f'There is no application token: set pushover_api_token (e.g. "${{{TOKEN_ENV}}}") '
            f"or the environment variable {TOKEN_ENV}; create an application at "
            "https://pushover.net/apps/build for one."
        )
    return cls.from_section("pushover", values)


def validate_user(section: Mapping[str, Any], user_key: str = "") -> Dict[str, Any]:
    """Whether Pushover knows a user (or group) key, and the user's devices."""
    from .channel import error_detail

    push = channel(section, pushover_user=user_key)
    if not push.pushover_user:
        raise ValueError(
            "There is no user key to check: give user_key, or set pushover_user in [user] "
            "(the user key on the user's Pushover dashboard, https://pushover.net)."
        )
    assert push.pushover_api_token is not None
    try:
        response = requests.post(
            VALIDATE_URL,
            data={"token": push.pushover_api_token, "user": push.pushover_user},
            timeout=TIMEOUT,
        )
    except requests.RequestException as e:
        raise RuntimeError(
            f"Could not reach Pushover: {str(e).replace(push.pushover_api_token, '***')}"
        ) from None
    try:
        data: Any = response.json()
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    if response.ok and data.get("status") == 1:
        devices = [str(d) for d in data.get("devices") or []]
        result: Dict[str, Any] = {
            "valid": True,
            "group": bool(data.get("group")),
            "devices": devices,
        }
        if not devices and not result["group"]:
            result["hint"] = (
                "The key is valid but has no active device: install the Pushover app and "
                "sign in, or messages are not shown anywhere."
            )
        return result
    if data.get("token") == "invalid":
        raise RuntimeError(
            "Pushover does not know the application token: copy the API token of the "
            "application at https://pushover.net/apps again."
        )
    if response.status_code == 400 and data.get("user") == "invalid":
        return {"valid": False, "reason": error_detail(response, push.pushover_api_token)}
    raise RuntimeError(
        f"Pushover returned {response.status_code}: "
        f"{error_detail(response, push.pushover_api_token)}"
    )


def send_test(section: Mapping[str, Any]) -> Dict[str, Any]:
    """Send a test notification to pushover_user, through the channel's own code."""
    push = channel(section)
    if not push.pushover_user:
        raise ValueError("There is no pushover_user to send to: set it in [user].")
    push.send_message(TEST_TITLE, TEST_MESSAGE)
    return {"sent": True}


def tools(provider: str) -> List[Dict[str, Any]]:
    return [
        {
            "name": "validate_user",
            "help": (
                "Check a Pushover user (or group) key with the application token, before it "
                "is set as pushover_user in [user]: whether it is valid, and the user's "
                "devices. Also checks the token."
            ),
            "args": {
                "user_key": "(optional) the key to check; by default pushover_user of [user]"
            },
            "run": validate_user,
        },
        {
            "name": "send_test",
            "help": "Send a test notification to pushover_user, to check the setup.",
            "args": {},
            "run": send_test,
            "confirm": "Send a test Pushover notification to your devices?",
        },
    ]


def playbook(kind: str) -> str:
    if kind != "notification":
        return ""
    return (
        "- The application token: the user creates an application at "
        "https://pushover.net/apps/build (any name) and copies its API token into the "
        f'environment variable {TOKEN_ENV}; the section has pushover_api_token = "${{{TOKEN_ENV}}}".'
        "\n"
        "- Who receives is pushover_user in [user]: the user key on the user's Pushover "
        "dashboard (https://pushover.net), or a delivery group's key. When the user gives "
        "one, check it with pushover.validate_user (user_key) before setting it; it also says "
        "which devices will show the messages.\n"
        "- When both are set, offer pushover.send_test to check that notifications arrive."
    )
