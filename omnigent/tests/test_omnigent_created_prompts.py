"""omnigent_agent.py: a supervisor reports a prompt on any session its followed lead created (#1633)."""

import pytest
import test_omnigent_agent as base  # the faked server
from test_omnigent_agent import (  # noqa: F401  (the fixtures apply here by name)
    no_sleep,
)

omnigent_agent = base.omnigent_agent


def test_creations_are_the_live_top_level_sessions_it_made_from_one_listing_per_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rows = [
        {"id": "w1", "labels": {"omnigent.created_by_session_id": "k"}},  # as a live row names it
        {"id": "w6", "labels": {"omni.created_by": "k"}},  # a top-level start of this pack's
        {"id": "w2", "created_by_session_id": "k", "parent_session_id": "k"},  # mirrored: its own
        {"id": "w3", "created_by_session_id": "k", "archived": True},
        {"id": "w4", "created_by_session_id": "other"},
        {"id": "w5", "created_by_session_id": "k", "parent_session_id": "p"},
    ]
    calls: list[str] = []

    def call(method: str, path: str, body: object = None) -> dict:
        calls.append(path)
        if "after=" in path:
            return {"data": rows[3:]}
        return {"data": rows[:3], "has_more": True, "last_id": "w2"}

    og = omnigent_agent.Omnigent.__new__(omnigent_agent.Omnigent)
    og.call = call  # type: ignore[method-assign]
    assert og.creations("k") == ["w1", "w6", "w5"]
    assert og.creations("other") == ["w4"]
    assert len(calls) == 2  # two pages, read once for both leads
    monkeypatch.setattr(omnigent_agent, "CREATED_SECONDS", 0.0)
    og.creations("k")
    assert len(calls) == 4


def test_a_create_names_the_session_that_started_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(omnigent_agent, "own_id", lambda: "lead1")
    monkeypatch.setattr(omnigent_agent, "parent_id", lambda: None)
    calls = base._agent_server(
        monkeypatch,
        {
            "/v1/projects": {"data": []},
            "/v1/sessions": {"id": "s1"},
            "/v1/sessions/lead1": {"id": "lead1"},
        },
    )
    monkeypatch.setattr(
        omnigent_agent.Omnigent, "agent", lambda self, name: {"id": name, "harness": "x"}
    )
    omnigent_agent.Omnigent().create("claude-cloud", "t", top_level=True)
    assert calls[-1][2]["created_by_session_id"] == "lead1"
    omnigent_agent.Omnigent().create("claude-cloud", "t2")  # a child too: it inherits MCP services
    assert calls[-1][2]["created_by_session_id"] == "lead1"
