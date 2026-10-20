"""Fixtures for all tests: no network, and Pushover's API faked."""

from typing import Any, Dict, List

import pytest

TOKEN = "azGDORePK8gMaC0QOYAMyEEuzJnyUi"
USER = "uQiRzpo4DXghDmr9QzzfQu27cmVRsG"


class FakeResponse:
    """What requests returns: a status, and a JSON body (or text)."""

    def __init__(self, status_code: int = 200, body: Any = None) -> None:
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._body = {"status": 1, "request": "r"} if body is None else body
        self.text = str(self._body)

    def json(self) -> Any:
        if not isinstance(self._body, (dict, list)):
            raise ValueError("no JSON body")
        return self._body


class FakePushover:
    """Pushover's message API: records each post, answers with the next response."""

    def __init__(self) -> None:
        self.posts: List[Dict[str, Any]] = []
        self.responses: List[FakeResponse] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.posts.append({"url": url, **kwargs})
        return self.responses.pop(0) if self.responses else FakeResponse()

    @property
    def messages(self) -> List[Dict[str, Any]]:
        return [p["data"] for p in self.posts]


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """A request a test did not fake fails."""
    import requests  # type: ignore

    def refuse(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("tests must not use the network")

    monkeypatch.setattr(requests.Session, "request", refuse)
    monkeypatch.setattr(requests, "post", refuse)
    monkeypatch.setattr(requests, "get", refuse)


@pytest.fixture
def pushover(monkeypatch: pytest.MonkeyPatch) -> FakePushover:
    from aimm_pushover import channel

    fake = FakePushover()
    monkeypatch.setattr(channel.requests, "post", fake.post)
    return fake
