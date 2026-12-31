"""A lead's signature line names no private host unless GitHub says the workspace's repository is private (#5741).
Every host here is made up."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent

SID = "0" * 32
PRIVATE_HOST = "https://box.tail0000.ts.net:6767"


def link(
    monkeypatch: pytest.MonkeyPatch, base: str, private: str | None, calls: list | None = None
) -> str:
    """``lead_link`` on a server at ``base``; ``private`` is what GitHub answers, None for a read that fails."""

    def gh(*args: str, **_: Any) -> str:
        if calls is not None:
            calls.append(args)
        if private is None:
            raise omnigent_agent.Fail("no answer")
        return f"{private}\n"

    monkeypatch.setattr(omnigent_agent, "gh", gh)
    monkeypatch.setattr(omnigent_agent, "repo_slug", lambda *_: "owner/name")
    og: Any = SimpleNamespace(base=base, host_id="here")
    return omnigent_agent.lead_link(og, SID, None, None)


@pytest.mark.parametrize("base", [PRIVATE_HOST, "http://localhost:6767", "http://10.0.0.5"])
@pytest.mark.parametrize("private", ["false", None])
def test_a_private_host_is_dropped_unless_the_repository_is_private(
    monkeypatch: pytest.MonkeyPatch, base: str, private: str | None
) -> None:
    assert link(monkeypatch, base, private) == f"/c/{SID}"


def test_a_private_repository_keeps_the_link(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list = []
    assert link(monkeypatch, PRIVATE_HOST, "true", calls) == f"{PRIVATE_HOST}/c/{SID}"
    assert calls == [("api", "repos/owner/name", "--jq", ".private")]


def test_a_public_host_keeps_the_link_and_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list = []
    assert (
        link(monkeypatch, "https://example.com", "false", calls) == f"https://example.com/c/{SID}"
    )
    assert calls == []


def test_a_started_leads_signature_names_no_private_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FakeOmnigent()
    og.base = PRIVATE_HOST
    monkeypatch.setattr(omnigent_agent, "repo_slug", lambda *_: "owner/name")
    monkeypatch.setattr(omnigent_agent, "gh", lambda *_a, **_k: "false\n")
    report = tmp_path / "r.md"
    sid, _ = omnigent_agent.start(og, "claude", "t", "do X", report, None, 0, top_level=True)
    signed = omnigent_agent.brief_of(report).read_text().split("\n", 1)[0]
    assert signed.endswith(f" · Session: /c/{sid}")
    assert "ts.net" not in signed
