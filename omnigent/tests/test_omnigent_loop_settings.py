"""The loop config's operational keys (#2830, #4039) as omnigent_agent.py reads them from the repo's .agents/loop.yml:
`cloud`, `placement`, `agents.<role>.autocompact` and `agents.<role>.tools`, each through loop_config.py's one
resolver (omnigent_agent holds no parser of its own), which needs no gatekeeper package."""

import json
import subprocess
from pathlib import Path

import pytest
from test_omnigent_agent import omnigent_agent

CONFIG = """cloud:
  worker: claude-cloud
  gate: test
  env: dev
placement: auto
agents:
  lead:
    autocompact: 200k
  worker:
    tools: WebFetch, github
  verifier:
    tools: full
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    (root / ".agents").mkdir()
    return root


def write(repo: Path, text: str) -> str:
    """`text` as the repo's .agents/loop.yml, read afresh (a rewrite in the same clock tick keeps the mtime the
    config cache is keyed on)."""
    (repo / ".agents" / "loop.yml").write_text(text)
    omnigent_agent._CONFIGS.clear()
    return str(repo)


def test_cloud_is_the_agent_gate_and_env(repo: Path) -> None:
    held = omnigent_agent.cloud_worker(write(repo, CONFIG))
    assert held == omnigent_agent.CloudWorker("claude-cloud", "test", "dev")
    assert omnigent_agent.cloud_worker(write(repo, "cloud:\n  worker: none\n")) is None
    assert omnigent_agent.cloud_worker(write(repo, "placement: CI\n")) == (
        omnigent_agent.CloudWorker("claude-cloud", "", "")
    )


def placement(workspace: str) -> object:
    return omnigent_agent.agent_config(workspace).value("placement")[0]


def test_placement_is_same_machine_ci_or_auto_and_a_host_list_is_refused(repo: Path) -> None:
    assert placement(write(repo, CONFIG)) == "auto"
    for where in ("CI", "same machine"):
        assert placement(write(repo, f"placement: {where}\n")) == where
    for gone in ("placement:\n  hosts: []\n", "placement:\n  hosts: [box, mac]\n"):
        with pytest.raises(omnigent_agent.Fail, match="list of hosts is gone"):
            placement(write(repo, gone))


def test_the_leads_autocompact_is_the_window_the_lead_compacts_at(repo: Path) -> None:
    assert omnigent_agent.autocompact_args(write(repo, CONFIG)) == ["--autocompact", "200k"]


def test_an_autocompact_out_of_range_fails_the_start(repo: Path) -> None:
    with pytest.raises(omnigent_agent.Fail, match="100k to 1M"):
        omnigent_agent.autocompact_args(write(repo, CONFIG.replace("200k", "50k")))


def test_tools_are_the_roles_beyond_the_lean_set(repo: Path) -> None:
    workspace = write(repo, CONFIG)
    worker = omnigent_agent.lean_args(workspace, "worker")
    assert worker[:2] == ["--strict-mcp-config", "--tools"] and "WebFetch" in worker[2].split(",")
    assert "github" in worker[2].split(",")
    assert omnigent_agent.lean_args(workspace, "verifier") == []  # `full`: every configured tool


def test_full_among_other_names_never_widens_a_lean_role_to_every_tool(repo: Path) -> None:
    for role in ("worker", "verifier"):
        for named in ("full, NotebookEdit", "NotebookEdit"):
            text = f"agents:\n  {role}:\n    tools: {named}\n"
            args = omnigent_agent.lean_args(write(repo, text), role)
            assert args[:2] == ["--strict-mcp-config", "--tools"]  # lean, never every tool
            assert "NotebookEdit" in args[2].split(",")
            assert ("full" in args[2].split(",")) == named.startswith("full")  # a name
        scalar = f"agents:\n  {role}:\n    tools: full\n"
        assert omnigent_agent.lean_args(write(repo, scalar), role) == []
        with pytest.raises(
            omnigent_agent.Fail, match=f"agents.{role}.tools"
        ):  # a list is no tools value
            omnigent_agent.lean_args(write(repo, f"agents:\n  {role}:\n    tools: [full]\n"), role)


def test_a_server_called_full_beside_another_name_is_forwarded(
    repo: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    (repo / ".mcp.json").write_text(json.dumps({"mcpServers": {"full": {"command": "full-mcp"}}}))
    (tmp_path / "home").mkdir()
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    named = omnigent_agent.lean_args(
        write(repo, "agents:\n  worker:\n    tools: full, WebFetch\n"), "worker"
    )
    assert named[:2] == ["--strict-mcp-config", "--tools"] and "WebFetch" in named[2].split(",")
    assert "full-mcp" in named[-1]  # the server named `full` is forwarded
    alone = write(repo, "agents:\n  worker:\n    tools: full\n")
    assert omnigent_agent.lean_args(alone, "worker") == []


def test_a_misspelt_key_is_skipped_naming_it(
    repo: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # an ordinary read skips a key it has never heard of (#4790); `loop_config.py check` is what refuses it
    monkeypatch.setattr(omnigent_agent.LOOP_CONFIG, "_SKIPPED", set())
    root = write(repo, CONFIG.replace("autocompact", "autocompct"))
    assert omnigent_agent.autocompact_args(root) == []
    assert "autocompct: unknown key skipped" in capsys.readouterr().err


def test_the_loop_config_is_read_without_the_gatekeeper(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(omnigent_agent, "_load_gatekeeper", lambda: None)
    assert placement(write(repo, CONFIG)) == "auto"
