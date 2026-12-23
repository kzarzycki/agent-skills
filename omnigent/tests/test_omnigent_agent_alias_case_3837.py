"""omnigent_agent.py start takes an agent alias in any case and names what it knows when nothing matches (#3837)."""

from __future__ import annotations

import pytest
import test_omnigent_agent as base
from test_omnigent_agent import _agent_server

omnigent_agent = base.omnigent_agent


def test_an_alias_in_any_case_names_the_native_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    _agent_server(monkeypatch, {"/v1/agents": {"data": [{"name": "codex-native-ui", "id": "cx"}]}})
    assert omnigent_agent.Omnigent().agent("Codex")["id"] == "cx"


def test_an_unknown_agent_lists_the_aliases_and_the_registered_names(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _agent_server(
        monkeypatch,
        {
            "/v1/agents": {
                "data": [{"name": "codex-native-ui", "id": "cx"}, {"name": "agy", "id": "a"}]
            },
            "/v1/agents?scope=user": {"data": []},
        },
    )
    with pytest.raises(
        omnigent_agent.Fail, match=r"agent nope not registered; known: claude, codex, agy$"
    ):
        omnigent_agent.Omnigent().agent("nope")


@pytest.mark.parametrize(
    ("name", "mode"), [("Codex", "default"), ("CODEX", "default"), ("Claude", "plan")]
)
def test_start_takes_an_alias_in_any_case_with_its_permission_mode(
    tmp_path, name: str, mode: str
) -> None:
    og = base.FakeOmnigent()
    omnigent_agent.start(og, name, "t", "do X", tmp_path / "r.md", None, 0, permission_mode=mode)
