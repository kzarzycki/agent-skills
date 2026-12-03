"""omnigent_agent.py: agy and verifier starts per host role (#3083 story 4)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from test_omnigent_agent import FakeOmnigent, omnigent_agent


@pytest.mark.parametrize(
    "text,expected",
    [
        ("hosts:\n  orchestration: orch-host\n", "orch-host"),
        (
            "hosts:\n  table:\n    a/b: [worker-1]\n    orchestration: wrong\n  orchestration: orch-host\n",
            "orch-host",
        ),
        ("hosts: {table: {a/b: [worker-1]}, orchestration: orch-host}\n", "orch-host"),
        ("hygiene:\n  repos: [a/b]\n", None),
    ],
)
def test_orchestration_host_reads_values_file_forms(
    text: str, expected: str | None, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    f = tmp_path / "cos-values.yml"
    f.write_text(text)
    monkeypatch.setenv("COS_VALUES", str(f))
    assert omnigent_agent.orchestration_host() == expected


def test_orchestration_host_refuses_missing_cos_values(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COS_VALUES", str(tmp_path / "missing.yml"))
    with pytest.raises(omnigent_agent.Fail, match="COS_VALUES names"):
        omnigent_agent.orchestration_host()


def _setup_hosts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, orch: str = "orch-host"
) -> FakeOmnigent:
    og = FakeOmnigent()
    og.host = lambda n: {"orch-host": "h-orch", "worker-1": "h-w1"}[n]  # type: ignore[method-assign]
    og.host_names = {"h-orch": "orch-host", "h-w1": "worker-1", og.host_id: "local-host"}
    og.harnesses = {"antigravity-native-ui": "antigravity-native"}
    og.filesystem = lambda sid, path, method, body=None: None  # type: ignore[attr-defined]
    monkeypatch.setattr(omnigent_agent, "Omnigent", lambda: og)
    monkeypatch.setattr(omnigent_agent, "host_capacity", lambda *_a, **_k: (True, "ok"))
    values = tmp_path / "cos-values.yml"
    values.write_text(f"hosts:\n  orchestration: {orch}\n")
    monkeypatch.setenv("COS_VALUES", str(values))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "b.md").write_text("do the thing\n- Budget: 40 tool calls\n")
    return og


def test_agy_start_allowed_on_worker_host_and_manager_on_orchestration_host(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    _setup_hosts(tmp_path, monkeypatch)
    # agy on a worker host: allowed
    argv_worker = [
        "start",
        "antigravity-native-ui",
        "t-worker",
        "b.md",
        "/there/r1.md",
        "--top-level",
        "--host",
        "worker-1",
        "--workspace",
        "/there",
        "--permission-mode",
        "bypassPermissions",
    ]
    assert omnigent_agent.main(argv_worker) == 0

    # non-manager agy on the orchestration host: refused
    argv_orch_lead = [
        "start",
        "antigravity-native-ui",
        "t-orch-lead",
        "b.md",
        "/there/r2.md",
        "--top-level",
        "--host",
        "orch-host",
        "--workspace",
        "/there",
        "--permission-mode",
        "bypassPermissions",
    ]
    assert omnigent_agent.main(argv_orch_lead) == 1
    assert "only a manager role may start an agy session" in capsys.readouterr().err

    # manager agy on the orchestration host (via pm.md role): allowed
    argv_orch_mgr = [
        "start",
        "antigravity-native-ui",
        "t-orch-mgr",
        "b.md",
        "/there/r3.md",
        "--top-level",
        "--host",
        "orch-host",
        "--workspace",
        "/there",
        "--role",
        role_file("pm.md"),
        "--permission-mode",
        "bypassPermissions",
    ]
    assert omnigent_agent.main(argv_orch_mgr) == 0


def test_verifier_start_refused_on_orchestration_host_and_allowed_on_worker_host(
    tmp_path: Path,
    role_file: Callable[[str], str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    og = _setup_hosts(tmp_path, monkeypatch)
    og.models = lambda agent, host_id=None: ["gemini-4-neon-medium"]  # type: ignore[method-assign]
    v_role = role_file("verifier.md")

    # gemini/agy verifier on orchestration host: refused
    argv_orch = [
        "start",
        "codex",
        "t-ver-orch",
        "b.md",
        "/there/v1.md",
        "--top-level",
        "--host",
        "orch-host",
        "--workspace",
        "/there",
        "--role",
        v_role,
        "--verifier-route",
        "gemini",
        "--model",
        "gemini-4-neon-medium",
    ]
    assert omnigent_agent.main(argv_orch) == 1
    assert "verifiers never start there" in capsys.readouterr().err

    # gemini/agy verifier on worker host: allowed
    argv_worker = [
        "start",
        "codex",
        "t-ver-worker",
        "b.md",
        "/there/v2.md",
        "--top-level",
        "--host",
        "worker-1",
        "--workspace",
        "/there",
        "--role",
        v_role,
        "--verifier-route",
        "gemini",
        "--model",
        "gemini-4-neon-medium",
    ]
    assert omnigent_agent.main(argv_worker) == 0
