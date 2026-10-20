"""Pushover through aimm's engine: a demo marketplace and AI, notified through Pushover (faked).

The base config has the ``[notification.pushover]`` section with the token; each tenant's own
file has its items and its ``[user]`` with its user key.
"""

from __future__ import annotations

from typing import Any, Dict

import pytest
from ai_marketplace_monitor.engine import Engine, EngineOptions, MemorySource
from ai_marketplace_monitor.evaluations import NOTIFIED, iter_evaluations
from ai_marketplace_monitor.seller import Seller
from ai_marketplace_monitor.testing import (
    DemoMarketplace,
    MemoryStore,
    demo_listing,
    install_demo_providers,
)

from tests.conftest import TOKEN, USER, FakePushover

OTHER_USER = "gznej3rKEVAvPUxu9vvNnqpmZpokzF"
FAST: Dict[str, Any] = {
    "poll_interval": 0,
    "notify_settle": 0.005,
    "retry_delay": 0.005,
    "idle_wait": 0.02,
}


def base() -> Dict[str, Any]:
    return {
        "monitor": {"tenant_sections": ["item", "notification", "user"]},
        "marketplace": {"demo": {"search_city": "houston"}},
        "ai": {"demo": {}},
        "notification": {"pushover": {"pushover_api_token": TOKEN}},
    }


def tenant(user_key: str, **sections: Any) -> Dict[str, Any]:
    return {
        "item": {"bike": {"search_phrases": "bike"}},
        "user": {"pushover_user": user_key},
        **sections,
    }


def stock(engine: Engine) -> None:
    for marketplace in engine.instances(DemoMarketplace):
        found = demo_listing("1", "Trek road bike")
        marketplace.results = {"bike": [found]}
        marketplace.details[found.id] = demo_listing(
            found.id, found.title, description="Good.", seller_id="s1"
        )
        marketplace.sellers["s1"] = Seller(id="s1", name="Pat")


async def test_each_tenant_is_notified_through_pushover(
    pushover: FakePushover, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_demo_providers(monkeypatch)
    source = MemorySource(base())
    source.set("alice", tenant(USER))
    source.set("bob", tenant(OTHER_USER))
    engine = Engine(source, EngineOptions(**FAST), store=MemoryStore())
    engine.open()
    assert engine.errors == {}
    stock(engine)
    await engine.start()
    await engine.drain()

    for user in ("alice", "bob"):
        records = {r.id: r.stage for r in iter_evaluations(engine.tenants[user].store)}
        assert records == {"1": NOTIFIED}
    messages = pushover.messages
    assert sorted(m["user"] for m in messages) == sorted([USER, OTHER_USER])
    for message in messages:
        assert message["token"] == TOKEN
        assert message["title"] == "Found 1 new bike from demo"
        assert "<b>Trek road bike</b>" in message["message"]
        assert message["url"] == "https://demo.example/item/1"
    await engine.stop()


async def test_a_tenant_file_cannot_set_the_token(
    pushover: FakePushover, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_demo_providers(monkeypatch)
    source = MemorySource(base())
    source.set("mine", tenant(USER, notification={"pushover": {"pushover_api_token": TOKEN}}))
    engine = Engine(source, EngineOptions(**FAST), store=MemoryStore())
    engine.open()
    assert engine.tenants == {}
    assert "a secret" in engine.errors["mine"][1]
    assert TOKEN not in engine.errors["mine"][1]
    engine.close()
