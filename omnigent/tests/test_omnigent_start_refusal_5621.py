"""`start` adopts a session only after a create lost in transit, never after a refusal (#5621)."""

import http.client
import io
import json
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest
from test_omnigent_agent import (  # noqa: F401  (the autouse fixtures)
    FakeOmnigent,
    no_sleep,
    omnigent_agent,
    this_repo,
    trusted_folders,
)


def http_error(code: int, detail: str = "") -> HTTPError:
    body = io.BytesIO(json.dumps({"detail": detail}).encode())
    return HTTPError("http://x/v1/sessions", code, "Refused", Message(), body)


class Broken(FakeOmnigent):
    """The server holds a session of the title, and the create's POST meets ``raised`` in the real
    ``Omnigent.call``."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, raised: Exception) -> None:
        super().__init__()
        self.finds = 0
        client = omnigent_agent.Omnigent.__new__(omnigent_agent.Omnigent)
        client.base, client._token = "http://x", "t"

        def urlopen(*_a: object, **_k: object) -> None:
            raise raised

        monkeypatch.setattr(omnigent_agent, "urlopen", urlopen)
        self.post = lambda: client.call("POST", "/v1/sessions", {})

    def create(self, *args: object, **kwargs: object) -> str:
        super().create(*args, **kwargs)  # type: ignore[arg-type]
        self.post()
        raise AssertionError("the POST was meant to fail")

    def find(self, title: str, after: float, top_level: bool = False) -> str | None:
        self.finds += 1
        return super().find(title, after, top_level)


@pytest.mark.parametrize(
    ("code", "detail"),
    [
        (503, "host 'h' is at its max_running_sessions (4)"),
        (503, "host 'h' is over its max_load"),
        (400, "bad request"),
        (403, "forbidden"),
        (429, "too many requests"),
        (500, "internal error"),
    ],
)
def test_a_refused_create_fails_at_once_and_briefs_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, code: int, detail: str
) -> None:
    og = Broken(monkeypatch, http_error(code, detail))
    with pytest.raises(omnigent_agent.Fail, match=f"start failed: POST /v1/sessions: HTTP {code}"):
        omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    assert og.finds == 0 and og.posts == 0


@pytest.mark.parametrize(
    "raised",
    [
        TimeoutError("timed out"),
        URLError(TimeoutError("timed out")),
        ConnectionResetError("reset"),
        http.client.IncompleteRead(b""),
        http_error(502),
        http_error(504),
    ],
    ids=["timeout", "urlerror", "reset", "cut-off", "502", "504"],
)
def test_a_create_lost_in_transit_adopts_and_briefs_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raised: Exception
) -> None:
    og = Broken(monkeypatch, raised)
    sid, _ = omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    assert sid == "s0" and og.finds == 1 and og.posts == 1


def test_a_create_that_failed_before_any_request_adopts_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = Broken(monkeypatch, TimeoutError("unused"))

    def no_token() -> None:
        raise omnigent_agent.Fail("no Omnigent token for http://x")

    og.post = no_token
    with pytest.raises(omnigent_agent.Fail, match="start failed: no Omnigent token"):
        omnigent_agent.start(og, "claude", "t", "do X", tmp_path / "r.md", None, 0)
    assert og.finds == 0 and og.posts == 0
