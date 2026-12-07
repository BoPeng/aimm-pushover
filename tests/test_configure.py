"""The configure chat's Pushover tools: check a user key and send a test, with the API faked."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import pytest

from aimm_pushover import PushoverNotificationConfig
from aimm_pushover import configure as cfg
from tests.conftest import TOKEN, USER, FakePushover, FakeResponse

OTHER = "gznej3rKEVAvPUxu9vvNnqpmZpokzF"


class FakeValidate:
    """users/validate.json: records each post, answers with the next response."""

    def __init__(self) -> None:
        self.posts: List[Dict[str, Any]] = []
        self.responses: List[Any] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.posts.append({"url": url, **kwargs})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


@pytest.fixture
def validate(monkeypatch: pytest.MonkeyPatch) -> FakeValidate:
    fake = FakeValidate()
    monkeypatch.setattr(cfg.requests, "post", fake.post)
    return fake


VALID = FakeResponse(
    200, {"status": 1, "group": 0, "devices": ["iphone", "desktop"], "request": "r"}
)


@pytest.fixture(autouse=True)
def no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PUSHOVER_API_TOKEN", raising=False)


def test_the_tools_and_playbook_are_offered() -> None:
    tools = {t["name"]: t for t in PushoverNotificationConfig.configure_tools("pushover")}
    assert set(tools) == {"validate_user", "send_test"}
    assert "confirm" not in tools["validate_user"] and tools["send_test"]["confirm"]
    text = PushoverNotificationConfig.playbook("notification")
    assert "pushover.validate_user" in text and "PUSHOVER_API_TOKEN" in text
    assert PushoverNotificationConfig.playbook("item") == ""


def test_validate_user_says_whether_the_key_is_valid(validate: FakeValidate) -> None:
    validate.responses.append(VALID)
    result = cfg.validate_user({"pushover_api_token": TOKEN, "pushover_user": USER})
    assert result == {"valid": True, "group": False, "devices": ["iphone", "desktop"]}
    assert validate.posts[0]["url"] == cfg.VALIDATE_URL
    assert validate.posts[0]["data"] == {"token": TOKEN, "user": USER}

    # a key the AI gives is checked instead of [user]'s
    validate.responses.append(
        FakeResponse(400, {"user": "invalid", "errors": ["user key is invalid"], "status": 0})
    )
    result = cfg.validate_user(
        {"pushover_api_token": TOKEN, "pushover_user": USER}, user_key=OTHER
    )
    assert result == {"valid": False, "reason": "user key is invalid"}
    assert validate.posts[1]["data"]["user"] == OTHER


def test_a_key_without_devices_is_explained(validate: FakeValidate) -> None:
    validate.responses.append(FakeResponse(200, {"status": 1, "group": 0, "devices": []}))
    result = cfg.validate_user({"pushover_api_token": TOKEN, "pushover_user": USER})
    assert result["valid"] is True and "no active device" in result["hint"]


def test_the_token_comes_from_the_environment(
    validate: FakeValidate, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(ValueError, match="PUSHOVER_API_TOKEN"):
        cfg.validate_user({"pushover_user": USER})
    monkeypatch.setenv("PUSHOVER_API_TOKEN", TOKEN)
    validate.responses.append(VALID)
    assert cfg.validate_user({}, user_key=USER)["valid"] is True
    assert validate.posts[0]["data"]["token"] == TOKEN
    with pytest.raises(ValueError, match="no user key"):
        cfg.validate_user({})


def test_errors_never_show_the_token(validate: FakeValidate) -> None:
    import requests  # type: ignore

    section = {"pushover_api_token": TOKEN, "pushover_user": USER}
    validate.responses.append(
        FakeResponse(400, {"token": "invalid", "errors": ["application token is invalid"]})
    )
    with pytest.raises(RuntimeError, match="does not know the application token") as e:
        cfg.validate_user(section)
    validate.responses.append(requests.ConnectionError(f"failed with token={TOKEN}"))
    with pytest.raises(RuntimeError, match="Could not reach") as e:
        cfg.validate_user(section)
    assert TOKEN not in str(e.value)
    validate.responses.append(FakeResponse(500, {"errors": [f"bad {TOKEN}"]}))
    with pytest.raises(RuntimeError, match="500") as e:
        cfg.validate_user(section)
    assert TOKEN not in str(e.value)
    # a malformed key is caught before asking Pushover
    with pytest.raises(ValueError, match="30 letters and digits"):
        cfg.validate_user(section, user_key="short")
    assert len(validate.posts) == 3


def test_send_test_sends_through_the_channel(pushover: FakePushover) -> None:
    with pytest.raises(ValueError, match="no pushover_user"):
        cfg.send_test({"pushover_api_token": TOKEN})
    assert cfg.send_test({"pushover_api_token": TOKEN, "pushover_user": USER}) == {"sent": True}
    message = pushover.messages[0]
    assert message["user"] == USER and "test message" in message["message"]


# --- through aimm-configure -------------------------------------------------------------------


async def test_the_configure_chat_runs_the_tools(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    validate: FakeValidate,
) -> None:
    configure = pytest.importorskip("aimm_configure")
    monkeypatch.setenv("PUSHOVER_API_TOKEN", TOKEN)
    path = tmp_path / "config.toml"
    path.write_text(
        '[notification.pushover]\ntype = "pushover"\n'
        'pushover_api_token = "${PUSHOVER_API_TOKEN}"\n'
        f'[user]\npushover_user = "{USER}"\n'
    )

    class Yes:
        async def say(self, text: str, kind: str = "info") -> None:
            pass

        async def ask(self, prompt: str) -> str:
            raise EOFError

        async def confirm(self, prompt: str) -> bool:
            return True

    tools = configure.ConfigTools(path, ui=Yes())
    assert {"pushover.validate_user", "pushover.send_test"} <= set(tools.plugin_tools)
    validate.responses.append(VALID)
    result = await tools.call("pushover.validate_user", {})
    assert result["valid"] is True and result["devices"] == ["iphone", "desktop"]
    assert validate.posts[0]["data"] == {"token": TOKEN, "user": USER}

    validate.responses.append(FakeResponse())
    assert (await tools.call("pushover.send_test", {}))["sent"] is True
    assert validate.posts[1]["url"].endswith("/messages.json")
    # not confirmed: nothing is sent
    assert (await configure.ConfigTools(path).call("pushover.send_test", {}))["confirm_required"]
    assert len(validate.posts) == 2

    guide = tools.guide("notification")
    assert "pushover.validate_user" in guide["tools"]
    assert "pushover.validate_user" in guide["playbook"]
