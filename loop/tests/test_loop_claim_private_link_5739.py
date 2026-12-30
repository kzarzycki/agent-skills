"""On a public repository no claim record names a private host: it holds `/c/<id>`, which still matches the claiming
session (#5739). Every host here is made up."""

from __future__ import annotations

from typing import Any

import pytest
from loop_claims import claim_harness, claims, session_fields  # noqa: F401  (fixtures)
from test_loop import loop
from test_loop_claim import (  # noqa: F401
    LOOP,
    build,
    claim_args,
    held,
    posted,
)

MINE, OTHER = "0" * 32, "1" * 32
LINK = f"https://box.tail0000.ts.net:6767/c/{MINE}"
THEIRS = f"https://peer.tail0000.ts.net:6767/c/{OTHER}"


@pytest.fixture(autouse=True)
def session(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOOP_SESSION_URL", LINK)


def visibility(monkeypatch: pytest.MonkeyPatch, private: bool | None) -> None:
    monkeypatch.setattr(loop.gatekeeper, "repo_settings", lambda: {"private": private})


@pytest.mark.parametrize(
    "server",
    [
        "https://box.tail0000.ts.net:6767",
        "http://localhost:6767",
        "http://127.0.0.1:6767",
        "http://10.0.0.5",
        "http://192.168.1.5",
        "http://172.16.0.5",
        "http://box.local",
        "http://box.internal",
        "http://box",
    ],
)
@pytest.mark.parametrize("private", [False, None])  # None: visibility not read
def test_a_private_host_is_posted_as_the_session_id_alone(
    monkeypatch: pytest.MonkeyPatch, server: str, private: bool | None
) -> None:
    visibility(monkeypatch, private)
    assert loop.posted_link(f"{server}/c/{MINE}") == f"/c/{MINE}"


def test_a_private_repo_and_a_public_host_keep_the_link(monkeypatch: pytest.MonkeyPatch) -> None:
    visibility(monkeypatch, True)
    assert loop.posted_link(LINK) == LINK
    visibility(monkeypatch, False)
    assert loop.posted_link(f"https://example.com/c/{MINE}") == f"https://example.com/c/{MINE}"


def test_no_record_or_field_of_a_claim_names_the_host(
    monkeypatch: pytest.MonkeyPatch,
    posted: list[tuple[int, str]],
    session_fields: list[tuple[Any, ...]],
) -> None:
    visibility(monkeypatch, False)
    monkeypatch.setattr(loop.gatekeeper, "assign", lambda *_a, **_k: None)
    assert build(monkeypatch, LOOP) == 0
    bodies = [body for _number, body in posted]
    assert f"Owner: /c/{MINE}\n" in bodies
    assert any(f"Session: /c/{MINE}" in body for body in bodies)
    assert not any("ts.net" in body for body in bodies)
    assert not any("ts.net" in str(call) for call in session_fields)


@pytest.mark.parametrize("recorded", [f"/c/{MINE}", LINK])  # LINK: written before #5739
def test_the_holder_is_not_refused_and_releases(
    monkeypatch: pytest.MonkeyPatch, posted: list[tuple[int, str]], recorded: str
) -> None:
    visibility(monkeypatch, False)
    monkeypatch.setattr(loop.gatekeeper, "assign", lambda *_a, **_k: None)
    assert build(monkeypatch, LOOP, held(recorded)) == 0
    assert [body for n, body in posted if n == 7] == [f"Owner: /c/{MINE}\n"]
    posted.clear()
    claim_args(monkeypatch, LOOP, held(recorded))
    assert loop.main(["claim", "1", "--release"]) == 0
    assert [body.split("\n")[0] for _n, body in posted] == ["Released: @owner"]


@pytest.mark.parametrize("recorded", [f"/c/{OTHER}", THEIRS])
def test_another_session_is_still_refused_and_a_takeover_names_no_host(
    monkeypatch: pytest.MonkeyPatch,
    posted: list[tuple[int, str]],
    recorded: str,
) -> None:
    visibility(monkeypatch, False)
    assert build(monkeypatch, LOOP, held(recorded)) == 1
    assert posted == []
    claim_args(monkeypatch, LOOP, held(recorded))
    assert loop.main(["claim", "1", "--takeover"]) == 0
    [(_number, body)] = posted
    assert f"From: /c/{OTHER}\nSession: /c/{MINE}" in body
    assert "ts.net" not in body
