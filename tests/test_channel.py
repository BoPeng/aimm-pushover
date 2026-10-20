"""Pushover notifications: [notification.*] sections, and posts to Pushover (faked)."""

from __future__ import annotations

import logging
from typing import Any, List

import pytest
from ai_marketplace_monitor.ai import AIResponse
from ai_marketplace_monitor.channels import notification_section, supported_channels
from ai_marketplace_monitor.digest import Digest, DigestListing, ItemDigest
from ai_marketplace_monitor.listing import Listing
from ai_marketplace_monitor.notification import NotificationStatus
from ai_marketplace_monitor.testing import demo_listing
from ai_marketplace_monitor.utils import is_sensitive_key

from aimm_pushover import PushoverError, PushoverNotificationConfig
from aimm_pushover.channel import (
    API_URL,
    MAX_MESSAGE_LENGTH,
    markdown_to_html,
    split_message,
)
from tests.conftest import TOKEN, USER, FakePushover, FakeResponse


def channel(**kwargs: Any) -> PushoverNotificationConfig:
    values = {"pushover_api_token": TOKEN, "pushover_user": USER, "max_retries": 1, **kwargs}
    return PushoverNotificationConfig(name="pushover", **values)


def rating(score: int = 5) -> AIResponse:
    return AIResponse(name="ai", score=score, comment="A good deal.")


def notify(config: PushoverNotificationConfig, listings: List[Listing]) -> bool:
    return config.notify(
        listings,
        [rating() for _ in listings],
        [NotificationStatus.NOT_NOTIFIED for _ in listings],
    )


# ------------------------------------------------------------------------------ sections


def test_the_plugin_is_registered() -> None:
    assert supported_channels["pushover"] is PushoverNotificationConfig


@pytest.mark.parametrize(
    ("name", "values"),
    [
        ("pushover", {}),  # by its name
        ("phone", {"type": "pushover"}),
        ("phone", {"pushover_api_token": TOKEN}),  # by its options
    ],
)
def test_the_sections_of_pushover(name: str, values: Any) -> None:
    assert isinstance(notification_section(name, values), PushoverNotificationConfig)


def test_the_token_is_a_secret_and_the_user_key_is_not() -> None:
    # a tenant file may set its user key, never the token
    assert is_sensitive_key("pushover_api_token")
    assert not is_sensitive_key("pushover_user")


def test_the_token_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PUSHOVER_API_TOKEN", TOKEN)
    assert channel(pushover_api_token="${PUSHOVER_API_TOKEN}").pushover_api_token == TOKEN


def test_an_unset_token_variable_sends_nothing(pushover: FakePushover) -> None:
    with pytest.warns(UserWarning, match="PUSHOVER_API_TOKEN"):
        config = channel(pushover_api_token="${PUSHOVER_API_TOKEN}")
    assert config.send_message_with_retry("t", "m") is False
    assert pushover.posts == []


@pytest.mark.parametrize("option", ["pushover_api_token", "pushover_user"])
def test_a_wrong_key_is_refused_without_its_value(option: str) -> None:
    with pytest.raises(ValueError, match="30 letters and digits") as error:
        channel(**{option: "not-a-key-but-a-secret"})
    assert "not-a-key-but-a-secret" not in str(error.value)


def test_keys_are_stripped() -> None:
    assert channel(pushover_user=f" {USER}\n").pushover_user == USER


def test_guidance() -> None:
    assert PushoverNotificationConfig.display_name == "Pushover"
    assert "Pushover" in PushoverNotificationConfig.type_description
    starter = PushoverNotificationConfig.starter_config("phone")
    assert starter.startswith("[notification.phone]\n")
    assert "${PUSHOVER_API_TOKEN}" in starter
    guide = PushoverNotificationConfig.option_help()
    assert guide["pushover_api_token"]["secret"] is True
    assert set(guide) == {"pushover_api_token", "pushover_user"}


# ------------------------------------------------------------------------------ messages


def test_markdown_becomes_pushover_html() -> None:
    text = "[4 (Good)] [**Bike [new] <x>**](https://a.b/c?d=1&e=2)\n**Seller**: a\\_b \\[1\\]"
    assert markdown_to_html(text) == (
        '[4 (Good)] <a href="https://a.b/c?d=1&amp;e=2"><b>Bike [new] &lt;x&gt;</b></a>\n'
        "<b>Seller</b>: a_b [1]"
    )


def test_a_markdown_message(pushover: FakePushover) -> None:
    listing = demo_listing("1", "Trek road bike", name="bike", description="Fast & light.")
    assert notify(channel(), [listing]) is True
    assert len(pushover.posts) == 1
    assert pushover.posts[0]["url"] == API_URL
    assert pushover.posts[0]["timeout"] == 10
    data = pushover.messages[0]
    assert data["token"] == TOKEN
    assert data["user"] == USER
    assert data["title"] == "Found 1 new bike from demo"
    assert data["html"] == 1
    assert '<a href="https://demo.example/item/1"><b>Trek road bike</b></a>' in data["message"]
    assert "Fast &amp; light." in data["message"]
    assert "<b>AI</b>: A good deal." in data["message"]
    assert data["message"].endswith(
        'Sent by <a href="https://github.com/BoPeng/ai-marketplace-monitor">AI Marketplace Monitor</a>'
    )
    # tapping the notification opens the first listing, without the search's query
    assert data["url"] == "https://demo.example/item/1"
    assert data["url_title"] == "Trek road bike"


def test_a_plain_text_message(pushover: FakePushover) -> None:
    assert notify(
        channel(message_format="plain_text"), [demo_listing("1", "A <b> bike", name="bike")]
    )
    data = pushover.messages[0]
    assert "html" not in data
    assert "A <b> bike" in data["message"]
    assert data["message"].endswith("Sent by https://github.com/BoPeng/ai-marketplace-monitor")


def test_a_long_message_is_sent_in_parts_of_whole_listings(pushover: FakePushover) -> None:
    listings = [
        demo_listing(str(i), f"Bike {i}", name="bike", description="x" * 300) for i in range(1, 6)
    ]
    assert notify(channel(), listings) is True
    parts = pushover.messages
    assert len(parts) > 1
    n = len(parts)
    assert [p["title"] for p in parts] == [
        f"Found 5 new bikes from demo ({i}/{n})" for i in range(1, n + 1)
    ]
    assert all(len(p["message"]) <= MAX_MESSAGE_LENGTH for p in parts)
    # every listing is in one part, whole
    text = "".join(p["message"] for p in parts)
    for i in range(1, 6):
        assert text.count(f"<b>Bike {i}</b>") == 1
    # only the first part links the first listing
    assert parts[0]["url"] == "https://demo.example/item/1"
    assert all("url" not in p for p in parts[1:])


def test_a_listing_too_long_for_pushover_is_cut_as_plain_text() -> None:
    piece = markdown_to_html("[**Bike**](https://a.b) " + "<&>" * 600)
    (part,) = split_message([piece], MAX_MESSAGE_LENGTH, True)
    assert len(part) <= MAX_MESSAGE_LENGTH
    assert part.startswith("Bike &lt;&amp;&gt;")
    assert part.endswith("…")
    assert "<a" not in part


def test_titles_and_link_titles_are_cut_to_pushover_limits(pushover: FakePushover) -> None:
    config = channel()
    config.message_listings = (demo_listing("1", "T" * 300),)
    assert config.send_message("x" * 300, "message")
    data = pushover.messages[0]
    assert len(data["title"]) == 250
    assert len(data["url_title"]) == 100


def test_the_digest_is_the_short_one(pushover: FakePushover) -> None:
    found = DigestListing(
        title="Trek road bike",
        price="$100",
        url="https://demo.example/item/1",
        location="Houston",
        item="bike",
        time=0,
        rating=5,
    )
    total = ItemDigest(name="Total", searches=3, notified=[found])
    digest = Digest(since=0, until=24 * 3600, total=total, items=[ItemDigest(name="bike")])
    assert channel().send_digest(digest) is True
    data = pushover.messages[0]
    assert data["title"] == "AI Marketplace Monitor daily digest: 1 match"
    assert '<a href="https://demo.example/item/1">Trek road bike</a>' in data["message"]
    # no listing of a message: nothing to open
    assert "url" not in data


# ------------------------------------------------------------------------------ errors


def test_an_error_never_shows_the_token(
    pushover: FakePushover, caplog: pytest.LogCaptureFixture
) -> None:
    pushover.responses = [
        FakeResponse(400, {"status": 0, "errors": [f"token {TOKEN} is invalid"]})
    ]
    config = channel()
    with pytest.raises(PushoverError) as error:
        config.send_message("t", "m")
    assert error.value.status_code == 400
    assert str(error.value) == "Pushover returned 400: token *** is invalid"

    pushover.responses = [FakeResponse(429, f"over quota {TOKEN}")] * 2
    logger = logging.getLogger("test")
    with caplog.at_level(logging.DEBUG):
        assert (
            channel(max_retries=2, retry_delay=0).send_message_with_retry("t", "m", logger)
            is False
        )
    assert "429" in caplog.text
    assert TOKEN not in caplog.text
