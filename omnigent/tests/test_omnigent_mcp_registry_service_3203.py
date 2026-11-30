"""omnigent_agent.py start passes --mcp-registry-service and OMNIGENT_MCP_REGISTRY_SERVICES
through to POST /v1/sessions as mcp_registry_services when non-empty (#3203)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import (  # noqa: F401  (fixtures apply by name)
    FakeOmnigent,
    no_model,
    no_sleep,
)

omnigent_agent = base.omnigent_agent


def _stub_og() -> tuple[Any, list[tuple[str, str, dict[str, Any]]]]:
    calls: list[tuple[str, str, dict[str, Any]]] = []
    og = object.__new__(omnigent_agent.Omnigent)
    og.host_id = "h1"
    og.agent_id = lambda agent: f"agent-{agent}"
    og.home = lambda _name: None

    def call(
        method: str, path: str, body: dict[str, Any] | None = None, **_kw: Any
    ) -> dict[str, Any]:
        calls.append((method, path, body or {}))
        return {"id": "s-created"}

    og.call = call
    return og, calls


def test_create_omits_mcp_registry_services_when_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OMNIGENT_MCP_REGISTRY_SERVICES", raising=False)
    og, calls = _stub_og()
    og.create("claude", "t")
    assert calls[0][:2] == ("POST", "/v1/sessions")
    assert "mcp_registry_services" not in calls[0][2]

    monkeypatch.setenv("OMNIGENT_MCP_REGISTRY_SERVICES", " ,  ")
    og.create("claude", "t", mcp_registry_services=["", "  "])
    assert "mcp_registry_services" not in calls[1][2]


def test_create_reads_env_and_merges_with_deduplication(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OMNIGENT_MCP_REGISTRY_SERVICES", " openrun , github , openrun ")
    og, calls = _stub_og()
    og.create("claude", "t", mcp_registry_services=["github", "slack", "openrun"])
    assert calls[0][2]["mcp_registry_services"] == ["openrun", "github", "slack"]


def test_start_cli_repeatable_flags_and_env_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setattr(omnigent_agent, "delivered", lambda *_a, **_kw: True)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "brief.md").write_text("do X")

    monkeypatch.setenv("OMNIGENT_MCP_REGISTRY_SERVICES", "openrun, github")
    rc = omnigent_agent.main(
        [
            "start",
            "claude",
            "t1",
            "brief.md",
            "r1.md",
            "--mcp-registry-service",
            "github",
            "--mcp-registry-service",
            "linear",
            "--mcp-registry-service",
            "openrun",
        ]
    )
    assert rc == 0
    assert og.mcp_registry_services["s0"] == ["openrun", "github", "linear"]


def test_start_cli_omits_when_unset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    og = FakeOmnigent()
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setattr(omnigent_agent, "delivered", lambda *_a, **_kw: True)
    monkeypatch.chdir(tmp_path)
    (tmp_path / "brief.md").write_text("do X")
    monkeypatch.delenv("OMNIGENT_MCP_REGISTRY_SERVICES", raising=False)

    rc = omnigent_agent.main(["start", "claude", "t2", "brief.md", "r2.md"])
    assert rc == 0
    assert "s0" not in og.mcp_registry_services
